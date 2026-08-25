"""리포트 — 리더보드 · diff · HTML, 그리고 베이스라인 승격."""

import pytest
from mproc.core import (
    CaseRecord,
    ModelRequest,
    ModelResponse,
    ParsedOutput,
    RunManifest,
    ScoreResult,
    Usage,
)
from mproc.experiments import build_summary, case_passed
from mproc.gates import build_gate
from mproc.reporting import diff_runs, format_diff, leaderboard, render_report
from mproc.reporting._text import pad, width
from mproc.storage import BaselineStore
from test_gates import summary  # 같은 모양을 두 번 쓰지 않는다


def record(case_id="c1", *, score=1.0, passed=True, error=None, parse_ok=True, tags=()):
    return CaseRecord(
        run_id="r",
        case_id=case_id,
        request=ModelRequest(prompt="p", case_id=case_id),
        response=ModelResponse(
            text="t", latency_ms=100, error=error, usage=Usage(input_tokens=5, output_tokens=2)
        ),
        parsed=ParsedOutput(ok=parse_ok, error=None if parse_ok else "깨짐"),
        scores=[ScoreResult(scorer="exact_match", score=score, passed=passed)],
        tags=list(tags),
    )


def manifest(run_id="r1", **kwargs):
    return RunManifest(
        run_id=run_id,
        name="receipt",
        started_at="2026-08-25T00:00:00+00:00",
        dataset={"name": "receipt", "version": "v4", "size": "10"},
        provider={"id": "anthropic", "model": "claude-sonnet-5"},
        prompt_version="receipt/v1",
        code_version="abc1234",
        totals={"scorers": ["exact_match"], "exact_match": 0.9, "records": 10},
        **kwargs,
    )


# --------------------------------------------------------------------- 요약


def test_케이스_통과는_호출과_파싱까지_본다():
    assert case_passed(record())
    assert not case_passed(record(error="타임아웃"))
    assert not case_passed(record(parse_ok=False))
    assert not case_passed(record(passed=False))


def test_점수만_내는_채점자는_통과_판정에서_뺀다():
    """0.73점이 통과인지는 그 채점자가 정할 일이지 여기서 추측할 일이 아니다."""
    r = record()
    r.scores = [ScoreResult(scorer="rouge_l", score=0.73, passed=None)]
    assert case_passed(r)


def test_요약은_게이트와_리포트가_함께_읽는_모양이다():
    s = build_summary(manifest(), [record("a"), record("b", passed=False)])
    assert s["run_id"] == "r1"
    assert s["dataset"]["version"] == "v4"
    assert s["case_pass"] == {"a": True, "b": False}


def test_레코드_없이도_만들어진다():
    """목록·리더보드에서는 manifest만 읽는다 — 10만 줄을 파싱할 이유가 없다."""
    assert build_summary(manifest())["case_pass"] == {}


# --------------------------------------------------------------------- diff


def test_구간이_겹치면_움직였다고_말하지_않는다():
    before = summary("r1", scores={"exact_match": 0.918}, ci={"exact_match": (0.89, 0.95)})
    after = summary("r2", scores={"exact_match": 0.915}, ci={"exact_match": (0.88, 0.94)})

    d = diff_runs(before, after)
    delta = next(m for m in d.metrics if m.metric == "exact_match")
    assert delta.delta == -0.003
    assert delta.overlapping and not delta.meaningful
    assert not d.changed, "0.3% 차이는 아무 말도 하지 않는다"


def test_구간이_떨어지면_의미가_있다():
    before = summary("r1", scores={"exact_match": 0.92}, ci={"exact_match": (0.91, 0.93)})
    after = summary("r2", scores={"exact_match": 0.85}, ci={"exact_match": (0.84, 0.86)})
    d = diff_runs(before, after)
    assert d.changed and d.metrics[0].meaningful


def test_한쪽에만_있는_지표도_보인다():
    """채점자를 넣거나 뺐다는 뜻이고, 그 사실이 diff에 보여야 한다."""
    before = summary("r1", scores={"exact_match": 0.9})
    after = summary("r2", scores={"exact_match": 0.9, "rouge_l": 0.7})
    d = diff_runs(before, after)
    added = next(m for m in d.metrics if m.metric == "rouge_l")
    assert added.baseline is None and added.delta is None


def test_전제가_달라진_것을_먼저_말한다():
    before = summary("r1", dataset_version="v4", model="claude-sonnet-5")
    after = summary("r2", dataset_version="v5", model="claude-opus-5")
    d = diff_runs(before, after)
    assert ("dataset_version", "v4", "v5") in d.drift
    assert d.changed


def test_뒤집힌_케이스():
    before = summary("r1", case_pass={"a": True, "b": False})
    after = summary("r2", case_pass={"a": False, "b": True})
    d = diff_runs(before, after)
    assert d.newly_failing == ["a"] and d.newly_passing == ["b"]


def test_텍스트로_찍는다():
    before = summary("r1", scores={"exact_match": 0.92}, ci={"exact_match": (0.86, 0.97)})
    after = summary("r2", scores={"exact_match": 0.88}, ci={"exact_match": (0.82, 0.94)})
    out = format_diff(diff_runs(before, after))
    assert "r1" in out and "r2" in out
    assert "-0.0400" in out
    assert "신뢰구간이 겹친다" in out


def test_아무것도_안_바뀌면_그렇게_말한다():
    assert "의미 있는 변화 없음" in format_diff(diff_runs(summary("r1"), summary("r1")))


# --------------------------------------------------------------------- 리더보드


def test_리더보드는_점수_옆에_구간을_붙인다():
    runs = [
        summary("r1", scores={"exact_match": 0.918}, ci={"exact_match": (0.89, 0.95)}),
        summary("r2", scores={"exact_match": 0.930}, ci={"exact_match": (0.90, 0.96)}),
    ]
    out = leaderboard(runs)
    assert out.index("r2") < out.index("r1"), "높은 점수가 위"
    assert "[0.900, 0.960]" in out


def test_지표가_없으면_시간순():
    out = leaderboard([{"run_id": "r1", "name": "a", "totals": {}}])
    assert "r1" in out


def test_빈_목록():
    assert leaderboard([]) == "실행 기록이 없다."


def test_한글이_섞여도_줄이_맞는다():
    """한글은 터미널에서 두 칸이다. 글자 수로 세면 표가 반드시 어긋난다."""
    assert width("지표") == 4 and width("ab") == 2
    assert len(pad("지표", 10)) == 8  # 4칸을 차지하므로 공백은 6개


# --------------------------------------------------------------------- HTML


def test_바깥을_부르지_않는다():
    """3주 뒤 인터넷 없이 열어도 똑같이 보여야 한다."""
    html = render_report(summary())
    for outside in ("http://", "https://", "//cdn", "src="):
        assert outside not in html


def test_판정과_지표와_슬라이스가_한_장에_있다():
    current = summary(
        scores={"exact_match": 0.80},
        by_tag={"선명": {"n": 8, "exact_match": 1.0}, "흐림": {"n": 2, "exact_match": 0.0}},
        parse_failure_rate=0.1,
    )
    gate = build_gate({"threshold": {"exact_match": {"min": 0.9}}}).evaluate(current, {})
    html = render_report(current, gate=gate)

    assert "막혔다" in html
    assert "0.8000" in html
    assert "흐림" in html and "선명" in html
    assert html.index("흐림") < html.index("선명"), "나쁜 슬라이스가 위에 온다"


def test_통과하면_통과라고_쓴다():
    gate = build_gate({"threshold": {"exact_match": {"min": 0.5}}}).evaluate(summary(), {})
    assert "배포를 막지 않는다" in render_report(summary(), gate=gate)


def test_실패한_케이스를_왜_실패했는지와_함께_보여준다():
    records = [record("ok"), record("깨짐", parse_ok=False), record("죽음", error="타임아웃")]
    html = render_report(summary(), records=records)
    assert "파싱 실패" in html and "호출 실패" in html
    assert "타임아웃" in html


def test_케이스_이름에_들어간_꺾쇠는_막는다():
    """실패 목록에 케이스 ID가 그대로 들어간다. 태그로 해석되면 문서가 깨진다."""
    html = render_report(summary(), records=[record("<script>", passed=False)])
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_베이스라인이_있으면_차이도_싣는다():
    before = summary("r1", scores={"exact_match": 0.92}, ci={"exact_match": (0.91, 0.93)})
    after = summary("r2", scores={"exact_match": 0.85}, ci={"exact_match": (0.84, 0.86)})
    html = render_report(after, baseline=before)
    assert "베이스라인과의 차이" in html and "-0.0700" in html


# --------------------------------------------------------------------- 베이스라인


def test_승격은_사본을_남긴다(tmp_path):
    """실행 폴더가 지워져도 기준은 남아야 한다."""
    store = BaselineStore(tmp_path)
    store.promote("prod", summary("r1"))

    assert (tmp_path / "_baselines" / "prod.json").exists()
    loaded = store.load("prod")
    assert loaded["promoted_from"] == "r1"
    assert loaded["promoted_at"]
    assert loaded["totals"]["exact_match"] == 0.90


def test_같은_이름은_덮어쓴다_그게_승격이다(tmp_path):
    store = BaselineStore(tmp_path)
    store.promote("prod", summary("r1", scores={"exact_match": 0.80}))
    store.promote("prod", summary("r2", scores={"exact_match": 0.95}))
    assert store.load("prod")["promoted_from"] == "r2"


def test_없는_이름은_None(tmp_path):
    assert BaselineStore(tmp_path).load("아무거나") is None
    assert BaselineStore(tmp_path).names() == []


def test_이름이_경로가_되지_않게_막는다(tmp_path):
    """이름이 곧 파일 경로가 된다. ../로 밖에 쓰게 두지 않는다."""
    with pytest.raises(ValueError):
        BaselineStore(tmp_path).promote("../../etc/passwd", summary())


def test_목록과_삭제(tmp_path):
    store = BaselineStore(tmp_path)
    store.promote("prod", summary("r1"))
    store.promote("실험", summary("r2"))
    assert store.names() == ["prod", "실험"]
    assert store.remove("prod") and not store.remove("prod")


def test_베이스라인은_실행_목록에_섞이지_않는다(tmp_path):
    """runs/ 밑에 나란히 살지만 실행이 아니다."""
    from mproc.storage import JsonlStore

    BaselineStore(tmp_path).promote("prod", summary("r1"))
    assert JsonlStore(root=tmp_path).list_runs() == []
