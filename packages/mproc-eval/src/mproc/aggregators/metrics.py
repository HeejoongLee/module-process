"""케이스 점수 → 실행 지표.

**여기서 두 가지가 붙는다.**

1. **신뢰구간** — 어제 91.5%, 오늘 91.8%. 좋아진 건가?
   구간이 ±2.5%라면 0.3% 차이는 아무 의미 없다. 그냥 흔들림이다.
   구간이 없으면 우연한 흔들림을 개선으로 착각하고 잘못된 결정을 내린다.

2. **태그별 분해** — 전체 91.8%만 보면 "괜찮네" 하고 넘어간다.
   쪼개서 보면 흐린 이미지에서 71.2%다. **평균은 문제를 숨긴다.**

부트스트랩은 고정 시드를 쓴다. 같은 데이터에서 구간이 실행할 때마다 흔들리면
그 구간을 믿고 판단할 수 없다.
"""

from __future__ import annotations

import random
from collections.abc import Iterable
from typing import Any

from mproc.core import CaseRecord

__all__ = ["aggregate", "bootstrap_ci", "percentile", "MetricsAggregator"]

DEFAULT_ITERATIONS = 2000
DEFAULT_SEED = 42


def percentile(values: list[float], p: float) -> float:
    """p번째 백분위수. p95는 평균보다 사용자 체감에 가깝다.

    선형 보간을 쓴다 — 500건에서 p95가 475번째와 476번째 사이에 있을 때
    둘 중 하나를 고르는 것보다 낫다.
    """
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * p
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    weight = position - low
    return float(ordered[low] * (1 - weight) + ordered[high] * weight)


def bootstrap_ci(
    values: list[float],
    *,
    confidence: float = 0.95,
    iterations: int = DEFAULT_ITERATIONS,
    seed: int = DEFAULT_SEED,
) -> tuple[float, float] | None:
    """평균의 신뢰구간을 부트스트랩으로 잡는다.

    데이터를 복원추출로 여러 번 다시 뽑아 매번 평균을 내고, 그 평균들의 분포에서
    구간을 읽는다. 점수 분포에 정규분포를 가정하지 않아도 된다는 것이 장점이다
    (0/1 점수가 대부분인 우리 경우에 정규분포 가정은 맞지 않는다).

    Returns:
        (하한, 상한). 2건 미만이면 None — 구간을 말할 수 없다.
    """
    n = len(values)
    if n < 2:
        return None

    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(iterations):
        total = 0.0
        for _ in range(n):
            total += values[rng.randrange(n)]
        means.append(total / n)

    means.sort()
    tail = (1 - confidence) / 2
    return (
        round(percentile(means, tail), 4),
        round(percentile(means, 1 - tail), 4),
    )


def aggregate(
    records: Iterable[CaseRecord],
    *,
    confidence: float = 0.95,
    iterations: int = DEFAULT_ITERATIONS,
    seed: int = DEFAULT_SEED,
    min_slice: int = 1,
) -> dict[str, Any]:
    """레코드들을 실행 지표 한 벌로 접는다.

    Args:
        min_slice: 이 수보다 적은 태그는 분해에서 뺀다. 3건짜리 슬라이스의
            정확도는 33%씩 튀어서 읽는 사람을 오도한다.

    실패한 케이스도 **분모에 남는다.** 빼면 정확도가 실제보다 높게 나온다.
    """
    scores: dict[str, list[float]] = {}
    passes: dict[str, list[bool]] = {}
    by_tag: dict[str, dict[str, list[float]]] = {}
    latencies: list[float] = []

    total = failed = parse_failed = from_cache = 0
    cost = 0.0
    input_tokens = output_tokens = 0

    for record in records:
        total += 1
        response = record.response
        if response.error:
            failed += 1
        if record.parsed is not None and not record.parsed.ok:
            parse_failed += 1
        if response.from_cache:
            from_cache += 1
        else:
            cost += response.cost_usd
        latencies.append(float(response.latency_ms))
        input_tokens += response.usage.input_tokens
        output_tokens += response.usage.output_tokens

        for score in record.scores:
            scores.setdefault(score.scorer, []).append(score.score)
            if score.passed is not None:
                passes.setdefault(score.scorer, []).append(score.passed)
            for tag in record.tags:
                by_tag.setdefault(tag, {}).setdefault(score.scorer, []).append(score.score)

    out: dict[str, Any] = {
        "cases": total,
        "records": total,
        "failed": failed,
        "parse_failure_rate": _ratio(parse_failed, total),
        "failure_rate": _ratio(failed, total),
        "cache_hit_rate": _ratio(from_cache, total),
        "cost_usd": round(cost, 6),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }

    if scores:
        # 어떤 지표가 있는지 이름으로 남긴다. 게이트(M5)가 이걸 보고 임계값을 건다.
        out["scorers"] = sorted(scores)

    for name, values in scores.items():
        out[name] = round(sum(values) / len(values), 4)
        ci = bootstrap_ci(values, confidence=confidence, iterations=iterations, seed=seed)
        if ci is not None:
            out[f"{name}_ci95"] = list(ci)
        if name in passes:
            out[f"{name}_pass_rate"] = _ratio(sum(passes[name]), len(passes[name]))

    if latencies:
        out["p50_latency_ms"] = round(percentile(latencies, 0.50))
        out["p95_latency_ms"] = round(percentile(latencies, 0.95))
        out["p99_latency_ms"] = round(percentile(latencies, 0.99))

    slices = {
        tag: {
            "n": max(len(v) for v in per_scorer.values()),
            **{name: round(sum(v) / len(v), 4) for name, v in per_scorer.items()},
        }
        for tag, per_scorer in by_tag.items()
        if per_scorer and max(len(v) for v in per_scorer.values()) >= min_slice
    }
    if slices:
        out["by_tag"] = dict(sorted(slices.items(), key=lambda kv: -kv[1]["n"]))

    return out


def worst_slices(totals: dict[str, Any], metric: str, *, limit: int = 3) -> list[tuple[str, Any]]:
    """가장 나쁜 슬라이스부터. **여기에 진짜 문제가 있다.**"""
    by_tag = totals.get("by_tag") or {}
    ranked = [
        (tag, stats) for tag, stats in by_tag.items() if isinstance(stats.get(metric), (int, float))
    ]
    ranked.sort(key=lambda kv: kv[1][metric])
    return ranked[:limit]


def _ratio(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


class MetricsAggregator:
    """`core.Aggregator` 프로토콜 구현."""

    def __init__(
        self,
        *,
        confidence: float = 0.95,
        iterations: int = DEFAULT_ITERATIONS,
        seed: int = DEFAULT_SEED,
        min_slice: int = 1,
    ) -> None:
        self.confidence = confidence
        self.iterations = iterations
        self.seed = seed
        self.min_slice = min_slice

    def aggregate(self, records: Iterable[CaseRecord]) -> dict[str, Any]:
        return aggregate(
            records,
            confidence=self.confidence,
            iterations=self.iterations,
            seed=self.seed,
            min_slice=self.min_slice,
        )
