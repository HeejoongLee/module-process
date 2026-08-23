"""mproc.aggregators — 케이스 점수 → 실행 지표.

신뢰구간이 없으면 우연한 흔들림을 개선으로 착각한다.
태그별 분해가 없으면 평균이 문제를 숨긴다.
"""

from mproc.aggregators.metrics import (
    MetricsAggregator,
    aggregate,
    bootstrap_ci,
    percentile,
    worst_slices,
)

__all__ = ["aggregate", "MetricsAggregator", "bootstrap_ci", "percentile", "worst_slices"]
