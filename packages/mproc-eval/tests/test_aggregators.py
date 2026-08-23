"""집계 — 신뢰구간과 태그별 분해.

이 둘이 없으면 두 가지 잘못을 저지른다.
흔들림을 개선으로 착각하고, 평균 뒤에 숨은 문제를 놓친다.
"""

import pytest
from mproc.aggregators import (
    MetricsAggregator,
    aggregate,
    bootstrap_ci,
    percentile,
    worst_slices,
)
from mproc.core import (
    Aggregator,
    CaseRecord,
    ModelRequest,
    ModelResponse,
    ParsedOutput,
    ScoreResult,
    Usage,
)

FAST = {"iterations": 400}


def record(
    case_id="c1",
    *,
    score=1.0,
    passed=None,
    tags=(),
    latency=100,
    error=None,
    parse_ok=True,
    cost=0.001,
    from_cache=False,
    scorer="exact_match",
):
    return CaseRecord(
        run_id="r",
        case_id=case_id,
        request=ModelRequest(prompt="p", case_id=case_id),
        response=ModelResponse(
            text="t",
            latency_ms=latency,
            error=error,
            cost_usd=cost,
            from_cache=from_cache,
            usage=Usage(input_tokens=10, output_tokens=2),
        ),
        parsed=ParsedOutput(ok=parse_ok, error=None if parse_ok else "깨짐"),
        scores=[ScoreResult(scorer=scorer, score=score, passed=passed)],
        tags=list(tags),
    )


# --------------------------------------------------------------------- 신뢰구간


def test_구간은_같은_데이터에서_항상_같다():
    """실행할 때마다 흔들리는 구간은 믿고 판단할 수 없다."""
    values = [1.0] * 8 + [0.0] * 2
    assert bootstrap_ci(values, **FAST) == bootstrap_ci(values, **FAST)


def test_구간이_평균을_감싼다():
    values = [1.0] * 90 + [0.0] * 10
    low, high = bootstrap_ci(values, **FAST)
    assert low <= 0.9 <= high
    assert 0.0 <= low < high <= 1.0


def test_표본이_적을수록_구간이_넓어진다():
    """10건에서 나온 0.9와 500건에서 나온 0.9는 같은 말이 아니다."""
    few = bootstrap_ci([1.0] * 9 + [0.0], **FAST)
    many = bootstrap_ci(([1.0] * 9 + [0.0]) * 50, **FAST)
    assert (few[1] - few[0]) > (many[1] - many[0]) * 3


def test_한_건으로는_구간을_말할_수_없다():
    assert bootstrap_ci([1.0]) is None
    assert bootstrap_ci([]) is None


def test_전부_같으면_구간이_한_점이다():
    assert bootstrap_ci([1.0] * 20, **FAST) == (1.0, 1.0)


def test_백분위수():
    values = [float(i) for i in range(1, 101)]
    assert percentile(values, 0.5) == pytest.approx(50.5)
    assert percentile(values, 0.95) == pytest.approx(95.05)
    assert percentile([], 0.5) == 0.0
    assert percentile([7.0], 0.9) == 7.0


# --------------------------------------------------------------------- 집계


def test_기본_지표():
    records = [record(f"c{i}", score=1.0 if i < 8 else 0.0) for i in range(10)]
    totals = aggregate(records, **FAST)

    assert totals["records"] == 10
    assert totals["exact_match"] == 0.8
    assert totals["scorers"] == ["exact_match"]
    assert len(totals["exact_match_ci95"]) == 2
    assert totals["cost_usd"] == pytest.approx(0.01)
    assert totals["input_tokens"] == 100


def test_지연은_백분위수로_본다():
    """평균보다 p95가 사용자 체감에 가깝다."""
    records = [record(f"c{i}", latency=100 + i * 100) for i in range(10)]
    totals = aggregate(records, **FAST)
    assert totals["p50_latency_ms"] == 550
    assert totals["p95_latency_ms"] > totals["p50_latency_ms"]


def test_실패와_파싱실패는_분모에_남는다():
    """빼면 정확도가 실제보다 높게 나온다."""
    records = [
        record("c1", score=1.0),
        record("c2", score=0.0, error="ConnectionError"),
        record("c3", score=0.0, parse_ok=False),
    ]
    totals = aggregate(records, **FAST)

    assert totals["records"] == 3
    assert totals["failed"] == 1
    assert totals["failure_rate"] == pytest.approx(0.3333, abs=1e-4)
    assert totals["parse_failure_rate"] == pytest.approx(0.3333, abs=1e-4)
    assert totals["exact_match"] == pytest.approx(0.3333, abs=1e-4)


def test_캐시_히트는_비용에_넣지_않는다():
    records = [record("c1", cost=0.01), record("c2", cost=0.01, from_cache=True)]
    totals = aggregate(records, **FAST)
    assert totals["cost_usd"] == pytest.approx(0.01)
    assert totals["cache_hit_rate"] == 0.5


def test_통과율은_점수와_따로_센다():
    records = [record("c1", score=0.75, passed=False), record("c2", score=1.0, passed=True)]
    totals = aggregate(records, **FAST)
    assert totals["exact_match"] == 0.875
    assert totals["exact_match_pass_rate"] == 0.5


def test_빈_입력():
    totals = aggregate([], **FAST)
    assert totals["records"] == 0
    assert totals["parse_failure_rate"] == 0.0
    assert "by_tag" not in totals


# --------------------------------------------------------------------- 슬라이스


def test_평균은_문제를_숨긴다():
    """전체 80%인데 흐린 이미지만 보면 0%다. 여기에 진짜 문제가 있다."""
    records = [record(f"clear{i}", score=1.0, tags=["선명", "편의점"]) for i in range(8)]
    records += [record(f"blur{i}", score=0.0, tags=["흐림", "편의점"]) for i in range(2)]
    totals = aggregate(records, **FAST)

    assert totals["exact_match"] == 0.8
    assert totals["by_tag"]["선명"] == {"n": 8, "exact_match": 1.0}
    assert totals["by_tag"]["흐림"] == {"n": 2, "exact_match": 0.0}
    assert totals["by_tag"]["편의점"]["n"] == 10


def test_슬라이스는_큰_것부터():
    records = [record("a", tags=["큰것"]) for _ in range(5)] + [record("b", tags=["작은것"])]
    tags = list(aggregate(records, **FAST)["by_tag"])
    assert tags == ["큰것", "작은것"]


def test_너무_작은_슬라이스는_뺀다():
    """3건짜리 슬라이스의 정확도는 33%씩 튀어서 읽는 사람을 오도한다."""
    records = [record(f"c{i}", tags=["많음"]) for i in range(10)]
    records += [record("x", tags=["적음"])]
    totals = aggregate(records, min_slice=5, **FAST)
    assert "많음" in totals["by_tag"]
    assert "적음" not in totals["by_tag"]


def test_가장_나쁜_슬라이스부터_뽑는다():
    records = [record(f"a{i}", score=1.0, tags=["선명"]) for i in range(5)]
    records += [record(f"b{i}", score=0.0, tags=["흐림"]) for i in range(3)]
    records += [record(f"c{i}", score=0.5, tags=["중간"]) for i in range(4)]

    worst = worst_slices(aggregate(records, **FAST), "exact_match", limit=2)
    assert [tag for tag, _ in worst] == ["흐림", "중간"]


def test_슬라이스가_없으면_빈_목록():
    assert worst_slices({}, "exact_match") == []


# --------------------------------------------------------------------- 프로토콜


def test_프로토콜을_만족한다():
    assert isinstance(MetricsAggregator(), Aggregator)


def test_설정을_바꿔_쓸_수_있다():
    records = [record(f"c{i}", score=float(i % 2)) for i in range(20)]
    narrow = MetricsAggregator(confidence=0.5, iterations=400).aggregate(records)
    wide = MetricsAggregator(confidence=0.99, iterations=400).aggregate(records)

    narrow_span = narrow["exact_match_ci95"][1] - narrow["exact_match_ci95"][0]
    wide_span = wide["exact_match_ci95"][1] - wide["exact_match_ci95"][0]
    assert wide_span > narrow_span
