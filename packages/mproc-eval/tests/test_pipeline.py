"""공정 1→7이 실제로 이어지는가.

부품을 직접 조립해서 돌린다 — 설정 파일도 CLI도 거치지 않는다.
`run_pipeline`은 데이터셋이 JSONL인지, 프로바이더가 무엇인지 모른다.
"""

import json

import pytest
from mproc.core import GenParams, RunManifest
from mproc.core.testing import FakeProvider
from mproc.datasets import JsonlDataset
from mproc.experiments import run_pipeline
from mproc.parsers import JsonParser
from mproc.prompts import PromptTemplate
from mproc.runner import Engine, MemoryCache, RetryPolicy
from mproc.scorers import ExactMatch, FieldExact, LatencyBudget, ParseOk
from mproc.storage import JsonlStore, utcnow

CASES = [
    {
        "id": f"receipt_{i:04d}",
        "inputs": {"receipt": f"GS25 {i}호점\n2026-08-19\n합계 {1000 * i}"},
        "expected": {"merchant": f"GS25 {i}호점", "total": 1000 * i},
        "tags": ["편의점"] if i % 2 else ["식당"],
    }
    for i in range(1, 11)
]


def dataset(tmp_path, cases=None):
    p = tmp_path / "golden.jsonl"
    p.write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in (cases or CASES)) + "\n",
        encoding="utf-8",
    )
    return JsonlDataset(p, version="v4", name="golden").load()


def renderer():
    return PromptTemplate(
        "영수증:\n{{ receipt }}\n\nJSON으로만 답하세요.", version="receipt/v1"
    )


def good_provider(**kw):
    """가맹점과 총액을 제대로 읽는 모델. 코드블록으로 감싸서 파서도 함께 시험한다."""
    import re

    def respond(req):
        m = re.search(r"영수증:\n(.+?)\n.*?합계 (\d+)", req.prompt, re.DOTALL)
        return (
            '네, 결과입니다.\n\n```json\n'
            f'{{"merchant": "{m.group(1)}", "total": {m.group(2)}}}\n```'
        )

    return FakeProvider(respond=respond, **kw)


def manifest(run_id, **kw):
    return RunManifest(
        run_id=run_id,
        name="test",
        started_at=utcnow(),
        dataset={"name": "golden", "version": "v4", "size": "10"},
        prompt_version="receipt/v1",
        **kw,
    )


async def run(tmp_path, *, provider=None, store=None, resume=False, engine_kw=None, cases=None):
    store = store or JsonlStore(root=tmp_path / "runs")
    engine = Engine(
        provider=provider or good_provider(),
        retry=RetryPolicy(max_attempts=1),
        **(engine_kw or {}),
    )
    return await run_pipeline(
        dataset=dataset(tmp_path, cases),
        renderer=renderer(),
        engine=engine,
        store=store,
        manifest=manifest(store.run_id),
        parser=JsonParser(),
        scorers=[ExactMatch(), FieldExact(), ParseOk(), LatencyBudget(5000)],
        params=GenParams(max_tokens=512),
        resume=resume,
    ), store


# --------------------------------------------------------------------- 기본


async def test_10건이_처음부터_끝까지_흐른다(tmp_path):
    result, store = await run(tmp_path)

    assert result.cases == 10
    assert result.records == 10
    assert result.failed == 0
    assert result.scores["exact_match"] == 1.0
    assert result.scores["parse_ok"] == 1.0

    records = list(store.load_records())
    assert len(records) == 10
    assert {r.case_id for r in records} == {c["id"] for c in CASES}


async def test_레코드가_전_과정을_담는다(tmp_path):
    _, store = await run(tmp_path)
    rec = next(iter(store.load_records()))

    assert rec.request.prompt.startswith("영수증:")
    assert rec.request.prompt_version == "receipt/v1"
    assert rec.request.params.max_tokens == 512
    assert rec.response.text
    assert rec.parsed.ok
    assert {s.scorer for s in rec.scores} == {
        "exact_match", "field_exact", "parse_ok", "latency_budget"
    }
    assert rec.tags


async def test_manifest가_조건을_남긴다(tmp_path):
    result, store = await run(tmp_path)
    m = store.load_manifest()

    assert m.dataset["version"] == "v4"
    assert m.prompt_version == "receipt/v1"
    assert m.finished_at
    assert m.totals["records"] == 10
    assert m.totals["exact_match"] == result.scores["exact_match"]


async def test_틀린_모델은_점수로_드러난다(tmp_path):
    """총액을 항상 0으로 읽는 모델."""
    import re

    def wrong(req):
        m = re.search(r"영수증:\n(.+?)\n", req.prompt)
        return f'{{"merchant": "{m.group(1)}", "total": 0}}'

    result, _ = await run(tmp_path, provider=FakeProvider(respond=wrong))
    assert result.scores["exact_match"] == 0.0
    assert result.scores["field_exact"] == 0.5, "가맹점은 맞고 총액만 틀렸다"
    assert result.scores["parse_ok"] == 1.0


async def test_파싱_실패는_기록되고_분모에_남는다(tmp_path):
    """실패를 빼면 정확도가 실제보다 높게 나온다."""
    provider = FakeProvider(responses=["죄송합니다. 못 읽겠습니다."])
    result, store = await run(tmp_path, provider=provider)

    assert result.records == 10
    assert result.parse_failed == 10
    assert result.scores["parse_ok"] == 0.0
    assert result.scores["exact_match"] == 0.0
    assert store.load_manifest().totals["parse_failure_rate"] == 1.0


async def test_호출이_실패해도_레코드는_남는다(tmp_path):
    from mproc.core import AuthError

    provider = FakeProvider(raises=[AuthError("401")] * 20)
    result, store = await run(tmp_path, provider=provider)

    assert result.records == 10
    assert result.failed == 10
    records = list(store.load_records())
    assert all(r.response.error for r in records)
    assert store.load_manifest().totals["failed"] == 10


# --------------------------------------------------------------------- 재개


async def test_예산이_끊어도_받은_것은_남는다(tmp_path):
    provider = good_provider(cost_per_call=0.004)
    result, store = await run(
        tmp_path, provider=provider, engine_kw={"concurrency": 1, "budget_usd": 0.012}
    )

    assert result.stopped_reason and "예산" in result.stopped_reason
    assert result.records == 3, "상한을 넘긴 응답까지는 저장된다"
    assert len(list(store.load_records())) == 3


async def test_중단_후_재개하면_나머지만_돈다(tmp_path):
    """480건에서 죽어도 481번부터 시작한다."""
    provider = good_provider(cost_per_call=0.004)
    first, store = await run(
        tmp_path, provider=provider, engine_kw={"concurrency": 1, "budget_usd": 0.012}
    )
    assert first.records == 3
    calls_before = provider.call_count

    second, _ = await run(tmp_path, provider=provider, store=store, resume=True)

    assert second.skipped == 3, "이미 끝난 3건은 건너뛴다"
    assert second.written == 7
    assert second.records == 10, "manifest는 실행 전체를 말해야 한다"
    assert provider.call_count == calls_before + 7

    ids = [r.case_id for r in store.load_records()]
    assert len(ids) == 10 and len(set(ids)) == 10, "중복 없이 10건"


async def test_이어한_실행의_지표는_전체를_말한다(tmp_path):
    """이번 세션이 2건이어도 실행은 10건짜리다."""
    import re

    def half_wrong(req):
        m = re.search(r"영수증:\n(.+?)\n.*?합계 (\d+)", req.prompt, re.DOTALL)
        total = m.group(2) if "1호점" not in m.group(1) else "0"
        return f'{{"merchant": "{m.group(1)}", "total": {total}}}'

    provider = FakeProvider(respond=half_wrong, cost_per_call=0.004)
    _, store = await run(
        tmp_path, provider=provider, engine_kw={"concurrency": 1, "budget_usd": 0.012}
    )
    second, _ = await run(tmp_path, provider=provider, store=store, resume=True)

    assert second.records == 10
    assert second.scores["exact_match"] == 0.9, "10건 중 1건만 틀렸다"
    assert second.cost_usd == pytest.approx(0.04), "비용은 세션의 합이다"


async def test_캐시가_있으면_다시_부르지_않는다(tmp_path):
    provider = good_provider()
    cache = MemoryCache()
    await run(tmp_path, provider=provider, engine_kw={"cache": cache})
    first_calls = provider.call_count

    await run(tmp_path, provider=provider, engine_kw={"cache": cache})
    assert provider.call_count == first_calls, "두 번째 실행은 전부 캐시에서 나온다"


# --------------------------------------------------------------------- 경계


async def test_미디어가_있는데_media_store가_없으면_거절한다(tmp_path):
    cases = [{**CASES[0], "media": [{"kind": "image", "uri": "file://x.jpg"}]}]
    with pytest.raises(ValueError) as e:
        await run(tmp_path, cases=cases)
    assert "media_store" in str(e.value)


async def test_채점자_하나가_죽어도_실행은_계속된다(tmp_path):
    class Broken:
        name = "broken"
        requires_reference = False

        async def score(self, case, parsed, resp):
            raise RuntimeError("채점자 버그")

    store = JsonlStore(root=tmp_path / "runs")
    engine = Engine(provider=good_provider(), retry=RetryPolicy(max_attempts=1))
    result = await run_pipeline(
        dataset=dataset(tmp_path),
        renderer=renderer(),
        engine=engine,
        store=store,
        manifest=manifest(store.run_id),
        parser=JsonParser(),
        scorers=[Broken(), ExactMatch()],
    )
    assert result.records == 10
    assert result.scores["exact_match"] == 1.0
    assert result.scores["broken"] == 0.0


# --------------------------------------------------------------------- 프롬프트가 같은 케이스


TWINS = [
    {"id": "a", "inputs": {"receipt": "GS25\n2026-08-19\n합계 1000"},
     "expected": {"merchant": "GS25", "total": 1000}, "tags": ["쌍둥이"]},
    {"id": "b", "inputs": {"receipt": "GS25\n2026-08-19\n합계 1000"},
     "expected": {"merchant": "GS25", "total": 1000}, "tags": ["쌍둥이"]},
    {"id": "c", "inputs": {"receipt": "CU\n2026-08-19\n합계 2000"},
     "expected": {"merchant": "CU", "total": 2000}, "tags": ["혼자"]},
]


async def test_같은_프롬프트는_한_번만_보내고_레코드는_둘_남긴다(tmp_path):
    """골든셋 200건에서 레코드가 204개 나와서 발견한 버그다.

    케이스마다 요청을 만들어 보내면 응답이 둘 오고, 그 각각이 케이스 둘 모두에
    레코드를 써서 개수가 제곱으로 불어난다. 캐시가 꺼져 있으면 돈도 두 번 낸다.
    """
    provider = good_provider(cost_per_call=0.01)
    result, store = await run(tmp_path, provider=provider, cases=TWINS,
                              engine_kw={"cache": None})

    records = list(store.load_records())
    assert len(records) == 3, "케이스가 셋이면 레코드도 셋이다"
    assert {r.case_id for r in records} == {"a", "b", "c"}
    assert len(provider.calls) == 2, "쌍둥이에게는 한 번만 묻는다"
    assert result.cost_usd == pytest.approx(0.02)


async def test_쌍둥이_중_한쪽만_기록됐으면_다시_돌린다(tmp_path):
    """열쇠만 보고 건너뛰면 한 건이 영영 비어 있게 된다."""
    store = JsonlStore(root=tmp_path / "runs")
    result, store = await run(tmp_path, store=store, cases=TWINS)

    # 쌍둥이 한쪽의 레코드를 지운다 -- 팬아웃 도중에 죽은 상황이다.
    path = store.results_path()
    kept = [ln for ln in path.read_text(encoding="utf-8").splitlines()
            if json.loads(ln)["case_id"] != "b"]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")

    result, store = await run(tmp_path, store=store, cases=TWINS, resume=True)
    ids = [r.case_id for r in store.load_records()]
    assert sorted(ids) == ["a", "b", "c"], ids
