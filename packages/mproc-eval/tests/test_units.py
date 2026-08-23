"""datasets · storage · scorers · config · registry."""

import json

import pytest
from mproc.config import Config, load_config, substitute_env
from mproc.core import (
    ContractViolation,
    ModelRequest,
    ModelResponse,
    ParsedOutput,
    RunManifest,
    Usage,
)
from mproc.core.testing import make_case, make_response
from mproc.datasets import JsonlDataset, filter_by_tags, sample, split
from mproc.registry import build_provider, build_scorers
from mproc.scorers import Contains, ExactMatch, FieldExact, LatencyBudget, ParseOk
from mproc.storage import JsonlStore, new_run_id

CASE = {
    "id": "receipt_0142",
    "inputs": {"receipt": "GS25"},
    "expected": {"merchant": "GS25 역삼점", "total": 12500},
    "tags": ["편의점", "선명"],
}


def write_jsonl(path, cases, meta=None):
    path.write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8"
    )
    if meta is not None:
        path.with_suffix(".meta.json").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8"
        )
    return path


# --------------------------------------------------------------------- datasets


def test_데이터셋을_읽는다(tmp_path):
    p = write_jsonl(tmp_path / "g.jsonl", [CASE], {"name": "golden", "version": "v4"})
    ds = JsonlDataset(p).load()
    assert ds.name == "golden" and ds.version == "v4"
    assert ds.cases[0].id == "receipt_0142"
    assert ds.cases[0].expected["total"] == 12500


def test_버전이_없으면_거절한다(tmp_path):
    """베이스라인 비교의 전제 조건이다(D4)."""
    p = write_jsonl(tmp_path / "g.jsonl", [CASE])
    with pytest.raises(ContractViolation) as e:
        JsonlDataset(p)
    assert "version" in str(e.value)


def test_id가_겹치면_거절한다(tmp_path):
    """'142번 케이스가 깨졌다'를 말할 수 없게 된다."""
    p = write_jsonl(tmp_path / "g.jsonl", [CASE, CASE], {"version": "v4"})
    with pytest.raises(ContractViolation) as e:
        JsonlDataset(p).load()
    assert "겹친다" in str(e.value)


def test_행_번호를_id로_쓰면_경고한다(tmp_path, caplog):
    cases = [{**CASE, "id": str(i)} for i in range(3)]
    p = write_jsonl(tmp_path / "g.jsonl", cases, {"version": "v4"})
    JsonlDataset(p).load()
    assert "행 번호" in caplog.text


def test_형식이_깨진_줄(tmp_path):
    p = tmp_path / "g.jsonl"
    p.write_text(json.dumps(CASE) + "\n{ 깨진 줄\n", encoding="utf-8")
    with pytest.raises(ContractViolation):
        JsonlDataset(p, version="v4").load()
    # strict=False면 그 줄만 건너뛴다
    assert len(JsonlDataset(p, version="v4", strict=False).load().cases) == 1


def test_빈_파일은_거절한다(tmp_path):
    p = tmp_path / "g.jsonl"
    p.write_text("\n\n", encoding="utf-8")
    with pytest.raises(ContractViolation):
        JsonlDataset(p, version="v4").load()


def test_샘플링은_seed로_재현된다(tmp_path):
    cases = [{**CASE, "id": f"c{i}"} for i in range(20)]
    ds = JsonlDataset(write_jsonl(tmp_path / "g.jsonl", cases, {"version": "v4"})).load()

    a = sample(ds, 5, seed=42)
    b = sample(ds, 5, seed=42)
    c = sample(ds, 5, seed=7)
    assert [x.id for x in a.cases] == [x.id for x in b.cases]
    assert [x.id for x in a.cases] != [x.id for x in c.cases]
    assert len(a.cases) == 5
    assert sample(ds, 100).cases == ds.cases


def test_태그로_쪼갠다(tmp_path):
    cases = [
        {**CASE, "id": "a", "tags": ["편의점", "흐림"]},
        {**CASE, "id": "b", "tags": ["식당", "선명"]},
    ]
    ds = JsonlDataset(write_jsonl(tmp_path / "g.jsonl", cases, {"version": "v4"})).load()
    assert [c.id for c in filter_by_tags(ds, ["흐림"]).cases] == ["a"]
    assert filter_by_tags(ds, ["흐림", "편의점"], mode="all").cases[0].id == "a"
    assert len(filter_by_tags(ds, ["흐림", "선명"]).cases) == 2


def test_홀드아웃을_떼어낸다(tmp_path):
    cases = [{**CASE, "id": f"c{i}"} for i in range(10)]
    ds = JsonlDataset(write_jsonl(tmp_path / "g.jsonl", cases, {"version": "v4"})).load()
    held, rest = split(ds, 0.3, seed=1)
    assert len(held.cases) == 3 and len(rest.cases) == 7
    assert not ({c.id for c in held.cases} & {c.id for c in rest.cases})


# --------------------------------------------------------------------- storage


def manifest(run_id):
    return RunManifest(run_id=run_id, name="t", started_at="2026-08-23T00:00:00Z")


def record(store, case_id, *, key, error=None, score=1.0):
    from mproc.core import CaseRecord, ScoreResult

    return CaseRecord(
        run_id=store.run_id,
        case_id=case_id,
        request=ModelRequest(prompt="p", case_id=case_id),
        response=ModelResponse(
            text="t", request_id=key, error=error, usage=Usage(output_tokens=3), cost_usd=0.001
        ),
        parsed=ParsedOutput(ok=True, value={"a": 1}),
        scores=[ScoreResult(scorer="exact_match", score=score)],
        tags=["편의점"],
    )


def test_실행을_열고_쓰고_닫는다(tmp_path):
    store = JsonlStore(root=tmp_path)
    store.open_run(manifest(store.run_id))
    store.append(record(store, "c1", key="k1"))
    store.append(record(store, "c2", key="k2"))
    store.close_run({"cases": 2, "exact_match": 1.0})

    assert store.results_path().exists()
    assert len(list(store.load_records())) == 2
    m = store.load_manifest()
    assert m.totals["cases"] == 2 and m.finished_at


def test_레코드_하나로_전_과정을_재구성한다(tmp_path):
    store = JsonlStore(root=tmp_path)
    store.open_run(manifest(store.run_id))
    store.append(record(store, "c1", key="k1"))
    store.close_run({})

    loaded = next(iter(store.load_records()))
    assert loaded.request.prompt == "p"
    assert loaded.response.text == "t"
    assert loaded.parsed.value == {"a": 1}
    assert loaded.scores[0].scorer == "exact_match"
    assert loaded.tags == ["편의점"]


def test_실패한_레코드는_끝난_것이_아니다(tmp_path):
    """다음 실행에서 다시 시도해야 한다."""
    store = JsonlStore(root=tmp_path)
    store.open_run(manifest(store.run_id))
    store.append(record(store, "c1", key="k1"))
    store.append(record(store, "c2", key="k2", error="ConnectionError"))
    store.close_run({})
    assert store.completed_keys() == {"k1"}


def test_죽어도_쓴_것은_남는다(tmp_path):
    """close_run을 못 불러도 파일에는 남아 있어야 한다 — 480건에서 죽는 상황."""
    store = JsonlStore(root=tmp_path)
    store.open_run(manifest(store.run_id))
    store.append(record(store, "c1", key="k1"))
    # close 없이 다른 프로세스가 읽는다
    other = JsonlStore(root=tmp_path, run_id=store.run_id)
    assert len(list(other.load_records())) == 1


def test_run_id는_정렬하면_시간순():
    ids = [new_run_id() for _ in range(5)]
    assert ids == sorted(ids)
    assert len(set(ids)) == 5
    assert len(ids[0]) == 26


def test_실행_목록(tmp_path):
    for _ in range(3):
        s = JsonlStore(root=tmp_path)
        s.open_run(manifest(s.run_id))
        s.close_run({})
    assert len(JsonlStore(root=tmp_path).list_runs()) == 3


# --------------------------------------------------------------------- scorers


async def test_완전일치():
    s = ExactMatch()
    case = make_case(expected={"total": 12500})
    hit = await s.score(case, ParsedOutput(ok=True, value={"total": 12500}), make_response())
    miss = await s.score(case, ParsedOutput(ok=True, value={"total": 12000}), make_response())
    assert hit.score == 1.0 and hit.passed
    assert miss.score == 0.0 and miss.detail["actual"] == {"total": 12000}


async def test_필드별_부분점수():
    """총액만 틀렸다와 전부 틀렸다를 구분할 수 없으면 원인 추적이 안 된다."""
    case = make_case(
        expected={"merchant": "GS25", "date": "2026-08-19", "total": 12500, "items": []}
    )
    parsed = ParsedOutput(
        ok=True, value={"merchant": "GS25", "date": "2026-08-19", "total": 12000, "items": []}
    )
    r = await FieldExact().score(case, parsed, make_response())
    assert r.score == 0.75
    assert r.passed is False
    assert r.detail["wrong"]["total"] == {"expected": 12500, "actual": 12000}


async def test_파싱_실패는_0점이지_제외가_아니다():
    """분모에서 빼면 정확도가 실제보다 높게 나온다."""
    r = await ExactMatch().score(
        make_case(expected="42"), ParsedOutput(ok=False, error="깨진 JSON"), make_response()
    )
    assert r.score == 0.0 and r.passed is False
    assert r.detail["reason"] == "파싱 실패"


async def test_지연_예산():
    """정확해도 느리면 제품에서는 실패다."""
    case = make_case()
    fast = await LatencyBudget(5000).score(case, None, make_response(latency_ms=3820))
    slow = await LatencyBudget(5000).score(case, None, make_response(latency_ms=6200))
    assert fast.passed and not slow.passed
    assert slow.detail == {"limit_ms": 5000, "actual_ms": 6200}


async def test_파싱_성공률():
    ok = await ParseOk().score(make_case(), ParsedOutput(ok=True, value=1), make_response())
    ng = await ParseOk().score(make_case(), ParsedOutput(ok=False, error="x"), make_response())
    assert ok.score == 1.0 and ng.score == 0.0


async def test_부분_문자열():
    resp = make_response(text="가맹점은 스타벅스입니다")
    r = await Contains().score(make_case(expected="스타벅스"), None, resp)
    assert r.passed


async def test_채점자는_프로토콜을_만족한다():
    from mproc.core import Scorer

    for s in (ExactMatch(), FieldExact(), LatencyBudget(1), ParseOk(), Contains()):
        assert isinstance(s, Scorer)


# --------------------------------------------------------------------- config


def test_환경변수를_치환한다(monkeypatch):
    monkeypatch.setenv("SERVICE_URL", "https://api.example.com")
    assert substitute_env("url: ${SERVICE_URL}") == "url: https://api.example.com"
    assert substitute_env("v: ${MISSING:-기본값}") == "v: 기본값"


def test_없는_환경변수는_시끄럽게_실패한다():
    """조용히 빈 문자열이 되면 엉뚱한 곳에 요청을 보낸다."""
    with pytest.raises(ContractViolation) as e:
        substitute_env("url: ${확실히_없는_변수}")
    assert "확실히_없는_변수" in str(e.value)


def test_설정을_읽는다(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL", "claude-sonnet-5")
    p = tmp_path / "c.yaml"
    p.write_text(
        "run:\n  name: nightly\n  max_cost_usd: 5.0\n"
        "dataset:\n  type: jsonl\n  path: d.jsonl\n"
        "provider:\n  type: cloud.anthropic\n  model: ${MODEL}\n"
        "prompt:\n  template: p.jinja\n"
        "scorers: [exact_match]\n",
        encoding="utf-8",
    )
    cfg = load_config(p)
    assert cfg.run.name == "nightly" and cfg.run.max_cost_usd == 5.0
    assert cfg.provider["model"] == "claude-sonnet-5"
    assert cfg.run.concurrency == 8  # 기본값
    assert cfg.hash() == load_config(p).hash()


def test_필수_항목이_없으면_거절한다(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("run:\n  name: x\n", encoding="utf-8")
    with pytest.raises(ContractViolation):
        load_config(p)


def test_설정_지문은_내용이_바뀌면_바뀐다():
    base = dict(dataset={"type": "jsonl"}, provider={"type": "fake"}, prompt={"text": "x"})
    a = Config(**base)
    b = Config(**{**base, "prompt": {"text": "y"}})
    assert a.hash() != b.hash()


# --------------------------------------------------------------------- registry


async def test_설정으로_만든_페이크는_결정적이다():
    """정규식 → 응답. 호출 순서와 무관하게 같은 프롬프트에 같은 답이 나온다."""
    p = build_provider(
        {"type": "fake", "script": {r"총액 (\d+)": r'{"total": \1}'}, "cost_per_call": 0.001}
    )
    a = await p.generate(ModelRequest(prompt="영수증 총액 12500 원"))
    b = await p.generate(ModelRequest(prompt="영수증 총액 900 원"))
    c = await p.generate(ModelRequest(prompt="영수증 총액 12500 원"))
    assert a.text == '{"total": 12500}'
    assert b.text == '{"total": 900}'
    assert c.text == a.text
    assert a.cost_usd == 0.001


def test_모르는_이름은_거절한다():
    with pytest.raises(ContractViolation) as e:
        build_provider({"type": "cloud.그런것없음"})
    assert "모르는 프로바이더" in str(e.value)
    with pytest.raises(ContractViolation):
        build_scorers(["없는_채점자"])


def test_채점자를_두_형태로_적을_수_있다():
    scorers = build_scorers(["exact_match", {"type": "latency_budget", "limit_ms": 3000}])
    assert [s.name for s in scorers] == ["exact_match", "latency_budget"]
    assert scorers[1].limit_ms == 3000
