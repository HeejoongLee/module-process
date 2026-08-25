"""게이트 — 배포를 막을 것인가.

여기서 확인하는 것은 두 가지다.
**진짜 회귀는 잡는가**, 그리고 **흔들림에는 흔들리지 않는가**.
"""

from mproc.core import Gate, GateResult
from mproc.gates import (
    DriftGate,
    FlipGate,
    RegressionGate,
    SliceGate,
    ThresholdGate,
    build_gate,
    overlaps,
)


def summary(
    run_id="r2",
    *,
    scores=None,
    ci=None,
    dataset_version="v4",
    prompt_version="receipt/v1",
    model="claude-sonnet-5",
    code_version="abc1234",
    by_tag=None,
    case_pass=None,
    **totals,
):
    scores = scores or {"exact_match": 0.90}
    body = {"scorers": sorted(scores), **scores, **totals}
    for name, span in (ci or {}).items():
        body[f"{name}_ci95"] = list(span)
    if by_tag:
        body["by_tag"] = by_tag
    return {
        "run_id": run_id,
        "name": "receipt",
        "dataset": {"name": "receipt", "version": dataset_version},
        "provider": {"id": "anthropic", "model": model},
        "prompt_version": prompt_version,
        "code_version": code_version,
        "totals": body,
        "case_pass": case_pass or {},
    }


# --------------------------------------------------------------------- 절대 기준


def test_선_아래로_내려가면_막는다():
    gate = build_gate({"threshold": {"exact_match": {"min": 0.92}}})
    r = gate.evaluate(summary(scores={"exact_match": 0.88}), {})
    assert not r.passed and r.exit_code == 1
    assert r.violations[0].kind == "threshold"


def test_방향이_반대인_지표():
    """정확도는 높을수록, 실패율은 낮을수록 좋다. 도구가 추측하게 두지 않는다."""
    gate = build_gate({"threshold": {"parse_failure_rate": {"max": 0.05}}})
    assert gate.evaluate(summary(parse_failure_rate=0.02), {}).passed
    assert not gate.evaluate(summary(parse_failure_rate=0.30), {}).passed


def test_임계값을_걸었는데_지표가_없으면_비교_불가다():
    """조용히 통과시키면 게이트가 있는 줄 알고 아무도 안 본다."""
    r = build_gate({"threshold": {"없는지표": {"min": 0.5}}}).evaluate(summary(), {})
    assert r.exit_code == 2 and r.blocked


def test_넘었지만_구간이_선을_걸치면_경고한다():
    """다음 실행에서 뒤집힐 수 있다는 뜻이다. 막지는 않고 말은 한다."""
    current = summary(scores={"exact_match": 0.93}, ci={"exact_match": (0.85, 0.99)})
    r = build_gate({"threshold": {"exact_match": {"min": 0.90}}}).evaluate(current, {})
    assert r.passed and not r.violations
    assert len(r.warnings) == 1 and "표본이 더 필요" in r.warnings[0].message


def test_strict는_구간_하한으로_판정한다():
    """넘은 것 같다가 아니라 넘었다고 말할 수 있는가."""
    current = summary(scores={"exact_match": 0.93}, ci={"exact_match": (0.85, 0.99)})
    r = build_gate({"strict": True, "threshold": {"exact_match": {"min": 0.90}}}).evaluate(
        current, {}
    )
    assert not r.passed
    assert "구간 하한" in r.violations[0].message


def test_짧게_쓴_임계값은_min이다():
    assert not build_gate({"threshold": {"exact_match": 0.95}}).evaluate(summary(), {}).passed


# --------------------------------------------------------------------- 슬라이스


def test_평균은_통과하는데_슬라이스가_무너진_경우():
    """M4에서 본 그림 그대로다. 전체 0.800, 흐림 0.000."""
    current = summary(
        scores={"exact_match": 0.80},
        by_tag={"선명": {"n": 8, "exact_match": 1.0}, "흐림": {"n": 6, "exact_match": 0.0}},
    )
    spec = {"threshold": {"exact_match": {"min": 0.75}}, "slice": {"exact_match": {"min": 0.5}}}
    r = build_gate(spec).evaluate(current, {})

    assert not r.passed, "전체 임계값만 걸면 이걸 영원히 놓친다"
    assert r.violations[0].metric == "exact_match[흐림]"


def test_너무_작은_슬라이스로는_막지_않는다():
    current = summary(by_tag={"희귀": {"n": 3, "exact_match": 0.0}})
    assert SliceGate({"exact_match": {"min": 0.5, "min_n": 5}}).check(current, {}) == ([], [])


# --------------------------------------------------------------------- 회귀 (D3)


def test_구간이_겹치는_하락은_막지_않고_경고한다():
    """**D3의 답이다.** 겹치는 차이는 회귀인지 흔들림인지 말할 수 없다."""
    before = summary("r1", scores={"exact_match": 0.92}, ci={"exact_match": (0.86, 0.97)})
    after = summary("r2", scores={"exact_match": 0.88}, ci={"exact_match": (0.82, 0.94)})

    r = build_gate({"regression": {"max_drop": 0.02}}).evaluate(after, before)
    assert r.passed and r.exit_code == 0
    assert "구간이 겹친다" in r.warnings[0].message


def test_구간이_떨어진_하락은_막는다():
    """골든셋이 커져서 구간이 좁아지면 같은 하락폭이 진짜 회귀가 된다."""
    before = summary("r1", scores={"exact_match": 0.92}, ci={"exact_match": (0.905, 0.935)})
    after = summary("r2", scores={"exact_match": 0.88}, ci={"exact_match": (0.865, 0.895)})

    r = build_gate({"regression": {"max_drop": 0.02}}).evaluate(after, before)
    assert not r.passed and r.violations[0].kind == "regression"
    assert r.violations[0].actual == 0.04


def test_구간을_안_보게_할_수도_있다():
    before = summary("r1", scores={"exact_match": 0.92}, ci={"exact_match": (0.86, 0.97)})
    after = summary("r2", scores={"exact_match": 0.88}, ci={"exact_match": (0.82, 0.94)})
    spec = {"regression": {"max_drop": 0.02, "require_separation": False}}
    assert not build_gate(spec).evaluate(after, before).passed


def test_올라간_것은_막지_않는다():
    before = summary("r1", scores={"exact_match": 0.80})
    after = summary("r2", scores={"exact_match": 0.95})
    assert build_gate({"regression": {"max_drop": 0.02}}).evaluate(after, before).passed


def test_베이스라인이_없으면_비교_불가다():
    """통과도 실패도 아니다. 사람이 할 일이 다르다."""
    r = build_gate({"regression": {}}).evaluate(summary(), {})
    assert r.exit_code == 2
    assert "베이스라인이 없다" in r.violations[0].message


def test_구간_겹침_판정():
    assert overlaps([0.8, 0.9], [0.85, 0.95])
    assert not overlaps([0.8, 0.9], [0.91, 0.99])
    assert not overlaps(None, [0.1, 0.2])


# --------------------------------------------------------------------- 드리프트 (D4)


def test_골든셋이_바뀌면_비교하지_않는다():
    """다른 시험지로 받은 점수를 나란히 놓는 것은 거짓말이다."""
    before = summary("r1", dataset_version="v4")
    after = summary("r2", dataset_version="v5", scores={"exact_match": 0.50})

    r = build_gate({"baseline": "prod", "regression": {}}).evaluate(after, before)
    assert r.exit_code == 2 and r.blocked
    assert any("dataset_version" in v.metric for v in r.violations)


def test_프롬프트와_모델이_바뀐_것은_말만_한다():
    before = summary("r1", prompt_version="receipt/v1", model="claude-sonnet-5")
    after = summary("r2", prompt_version="receipt/v2", model="claude-opus-5")

    r = build_gate({"baseline": "prod"}).evaluate(after, before)
    assert r.passed
    assert {w.metric for w in r.warnings} == {"prompt_version", "model"}


def test_정책은_바꿀_수_있다():
    before = summary("r1", dataset_version="v4")
    after = summary("r2", dataset_version="v5")
    spec = {"baseline": "p", "drift": {"dataset_version": "warn"}}
    assert build_gate(spec).evaluate(after, before).passed


def test_같으면_아무_말도_하지_않는다():
    assert DriftGate().check(summary("r2"), summary("r1")) == ([], [])


# --------------------------------------------------------------------- 뒤집힘


def test_평균은_같은데_다른_케이스가_깨졌다():
    """3개 고치고 3개 깨면 정확도는 한 자리도 안 움직인다. 그래도 다른 물건이다."""
    before = summary("r1", case_pass={"a": True, "b": True, "c": False})
    after = summary("r2", case_pass={"a": True, "b": False, "c": True})

    r = build_gate({"newly_failing": {"max": 0}}).evaluate(after, before)
    assert not r.passed
    assert r.newly_failing == ["b"] and r.newly_passing == ["c"]
    assert "1건이 실패로 뒤집혔다" in r.violations[0].message


def test_몇_건까지는_봐줄_수_있다():
    before = summary("r1", case_pass={"a": True, "b": True})
    after = summary("r2", case_pass={"a": False, "b": False})
    assert build_gate({"newly_failing": 2}).evaluate(after, before).passed


def test_케이스_정보가_없으면_판정하지_않는다():
    assert FlipGate().check(summary("r2"), summary("r1")) == ([], [])


# --------------------------------------------------------------------- 묶음


def test_게이트를_안_걸었으면_실패가_아니다():
    r = build_gate(None).evaluate(summary(), {})
    assert r.passed and r.exit_code == 0


def test_위반이_여럿이면_전부_보고한다():
    """첫 번째에서 멈추면 고치고 다시 돌릴 때마다 새 위반이 튀어나온다."""
    current = summary(scores={"exact_match": 0.50}, parse_failure_rate=0.4)
    spec = {"threshold": {"exact_match": {"min": 0.9}, "parse_failure_rate": {"max": 0.05}}}
    assert len(build_gate(spec).evaluate(current, {}).violations) == 2


def test_비교_불가가_단순_위반보다_우선한다():
    """골든셋이 바뀐 상황에서 점수가 낮다고 모델을 되돌리면 헛수고다."""
    before = summary("r1", dataset_version="v4")
    after = summary("r2", dataset_version="v5", scores={"exact_match": 0.10})
    spec = {"baseline": "p", "threshold": {"exact_match": {"min": 0.9}}}
    assert build_gate(spec).evaluate(after, before).exit_code == 2


def test_프로토콜을_만족한다():
    assert isinstance(build_gate({}), Gate)
    assert isinstance(build_gate({}).evaluate(summary(), {}), GateResult)


def test_규칙을_직접_조립해도_된다():
    """설정 파일 없이 코드에서 바로 쓰는 길 — 떼어내도 도는가."""
    from mproc.gates import CompositeGate

    gate = CompositeGate([ThresholdGate({"exact_match": {"min": 0.5}}), RegressionGate()])
    assert gate.evaluate(summary(), summary("r1")).passed
