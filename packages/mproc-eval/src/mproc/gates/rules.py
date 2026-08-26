"""판정 규칙 — 배포를 막을 것인가.

게이트는 **"어제보다 나빠졌는가"**에 답한다. 그런데 그 답이 모델의 흔들림에 흔들리면
게이트 자체가 쓸모없어진다. 두 방향으로 망가진다.

- 너무 예민하면 거짓 경보가 쌓이고, 사람들은 게이트를 꺼 버린다.
- 너무 둔하면 진짜 회귀가 통과한다.

**D3의 답이 여기에 있다.** `temperature=0`으로 흔들림을 없앨 수 없게 된 이상
(최신 모델은 그 파라미터를 아예 받지 않는다), 흔들림은 없애는 대상이 아니라
**측정하고 감안하는 대상**이다. 그래서 회귀 판정은 신뢰구간을 본다 — 하락폭이
임계를 넘어도 두 실행의 구간이 겹치면 위반이 아니라 경고로 남긴다.

이 모듈은 `mproc.core`만 import 한다. 저장소도, 집계도, 리포트도 모른다.
받는 것은 `experiments.summary`가 만든 요약 딕셔너리 두 개뿐이다.
"""

from __future__ import annotations

import math
from typing import Any

from mproc.core import GateResult, GateViolation

__all__ = [
    "ThresholdGate",
    "SliceGate",
    "RegressionGate",
    "DriftGate",
    "FlipGate",
    "CompositeGate",
    "build_gate",
    "overlaps",
    "paired_change",
]

# 드리프트 기본 정책. 골든셋이 바뀌면 비교 자체가 거짓말이므로 거부한다(D4).
DEFAULT_DRIFT = {
    "dataset_version": "block",
    "prompt_version": "warn",
    "model": "warn",
    "code_version": "off",
    "config_hash": "off",
}

_DRIFT_FIELDS = ("dataset_version", "prompt_version", "model", "code_version", "config_hash")


def overlaps(a: Any, b: Any) -> bool:
    """두 신뢰구간이 겹치는가. 겹치면 두 값의 차이를 이 데이터로는 구별할 수 없다."""
    if not a or not b or len(a) != 2 or len(b) != 2:
        return False
    return a[0] <= b[1] and b[0] <= a[1]


def paired_change(
    current: dict[str, Any], baseline: dict[str, Any], metric: str
) -> tuple[float, int, bool] | None:
    """같은 케이스끼리 짝지어 변화를 본다.

    **두 실행은 같은 골든셋을 풀었다.** 그런데 평균 두 개만 비교하면 그 짝을 버리는
    셈이라, 케이스마다 원래 다른 난이도가 전부 잡음으로 들어온다. 짝을 살리면
    "이 케이스가 어제는 맞고 오늘은 틀렸다"만 남는다.

    대응표본 t 통계량을 쓴다. 0/1 점수에서는 McNemar 정규근사와 같은 값이 되어,
    "뒤집힌 건수의 차이가 sqrt(뒤집힌 총수)의 1.96배를 넘는가"를 묻는 것과 같다.
    200건에서 4건만 뒤집혀도(2%p) 잡힌다 -- 구간 겹침 방식은 16건이 필요하다.

    부트스트랩을 쓰지 않는 이유: 게이트의 판정은 **주사위여서는 안 된다.**
    이 계산에는 난수가 없어 시드를 고를 일도 없다.

    Returns:
        (평균 변화, 짝지어진 케이스 수, 0과 다르다고 말할 수 있는가).
        짝지을 데이터가 없으면 None -- 그때는 부르는 쪽이 구간 겹침으로 물러난다.
    """
    now = (current or {}).get("case_scores") or {}
    before = (baseline or {}).get("case_scores") or {}
    if not now or not before:
        return None

    diffs = [
        float(now[cid][metric]) - float(before[cid][metric])
        for cid in now.keys() & before.keys()
        if metric in now[cid] and metric in before[cid]
    ]
    n = len(diffs)
    if n < 2:
        return None

    mean = sum(diffs) / n
    variance = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    if variance <= 0:
        # 모든 케이스가 똑같이 움직였다. 흔들림이 0이므로 조금만 달라도 진짜다.
        return mean, n, mean != 0.0
    return mean, n, abs(mean) / math.sqrt(variance / n) > 1.96


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _field(summary: dict[str, Any], name: str) -> Any:
    """요약에서 드리프트 항목 하나를 꺼낸다."""
    if name == "dataset_version":
        return (summary.get("dataset") or {}).get("version")
    if name == "model":
        provider = summary.get("provider") or {}
        return provider.get("model") or provider.get("id")
    return summary.get(name)


# --------------------------------------------------------------------- 절대 기준


class ThresholdGate:
    """이 선 아래로는 절대 안 된다.

    Args:
        spec: `{"exact_match": {"min": 0.9}, "parse_failure_rate": {"max": 0.05}}`.
            방향(min/max)을 명시하게 한 이유는 지표마다 좋은 쪽이 다르기 때문이다 --
            도구가 추측하면 언젠가 반대로 읽는다.
        strict: True면 점추정 대신 **신뢰구간 하한**으로 판정한다. "넘은 것 같다"가
            아니라 "넘었다고 말할 수 있다"를 요구하는 것이다. 표본이 작으면 통과하기
            어려워진다 -- 그게 정확한 신호다.
    """

    kind = "threshold"

    def __init__(self, spec: dict[str, Any], *, strict: bool = False) -> None:
        self.spec = spec or {}
        self.strict = strict

    def check(self, current: dict[str, Any], baseline: dict[str, Any]) -> tuple[list, list]:
        totals = current.get("totals") or {}
        bad: list[GateViolation] = []
        warn: list[GateViolation] = []

        for metric, limits in self.spec.items():
            actual = _num(totals.get(metric))
            if actual is None:
                bad.append(
                    GateViolation(
                        kind="contract",
                        metric=metric,
                        message=f"임계값을 걸었는데 지표가 없다: {metric}",
                    )
                )
                continue
            ci = totals.get(f"{metric}_ci95")
            for bound, limit in _limits(limits):
                self._one(metric, bound, limit, actual, ci, bad, warn)
        return bad, warn

    def _one(self, metric, bound, limit, actual, ci, bad, warn) -> None:
        judged = actual
        if self.strict and ci:
            judged = ci[0] if bound == "min" else ci[1]

        failed = judged < limit if bound == "min" else judged > limit
        if failed:
            how = "값"
            if self.strict and ci:
                how = "구간 하한" if bound == "min" else "구간 상한"
            bad.append(
                GateViolation(
                    kind="threshold",
                    metric=metric,
                    limit=limit,
                    actual=round(judged, 4),
                    message=f"{metric} {how} {judged:.4f}가 {bound} {limit}을 벗어났다",
                )
            )
            return

        # 통과는 했는데 구간이 선을 걸친다. 다음 실행에서 뒤집힐 수 있다는 뜻이다.
        if ci and not self.strict:
            crosses = ci[0] < limit if bound == "min" else ci[1] > limit
            if crosses:
                warn.append(
                    GateViolation(
                        kind="threshold",
                        metric=metric,
                        limit=limit,
                        actual=round(actual, 4),
                        message=(
                            f"{metric} {actual:.4f}는 넘었지만 구간 "
                            f"[{ci[0]:.3f}, {ci[1]:.3f}]가 {limit}을 걸친다 -- "
                            "표본이 더 필요하다"
                        ),
                    )
                )


class SliceGate:
    """평균은 통과하는데 특정 태그만 무너지는 경우를 잡는다.

    M4에서 본 그림이다 -- 전체 0.800인데 흐린 이미지만 보면 0.000이다.
    전체 임계값만 걸면 이걸 영원히 놓친다.

    Args:
        spec: `{"exact_match": {"min": 0.5, "min_n": 5}}`.
            `min_n`보다 작은 슬라이스는 건너뛴다 -- 3건짜리 정확도는 33%씩 튄다.
    """

    kind = "slice"

    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec or {}

    def check(self, current: dict[str, Any], baseline: dict[str, Any]) -> tuple[list, list]:
        by_tag = (current.get("totals") or {}).get("by_tag") or {}
        bad: list[GateViolation] = []

        for metric, limits in self.spec.items():
            min_n = int(limits.get("min_n", 5)) if isinstance(limits, dict) else 5
            for tag, stats in by_tag.items():
                actual = _num(stats.get(metric))
                if actual is None or stats.get("n", 0) < min_n:
                    continue
                for bound, limit in _limits(limits):
                    if (actual < limit) if bound == "min" else (actual > limit):
                        bad.append(
                            GateViolation(
                                kind="slice",
                                metric=f"{metric}[{tag}]",
                                limit=limit,
                                actual=actual,
                                message=(
                                    f"슬라이스 '{tag}'(n={stats['n']})의 {metric} "
                                    f"{actual:.4f}가 {bound} {limit}을 벗어났다"
                                ),
                            )
                        )
        return bad, []


# --------------------------------------------------------------------- 베이스라인 비교


class RegressionGate:
    """어제보다 나빠졌는가. **여기가 D3의 답이 사는 자리다.**

    Args:
        max_drop: 허용 하락폭. 절댓값이다(0.02 = 2%p).
        metrics: 볼 지표들. 생략하면 집계가 남긴 채점자 전부.
        method: 하락이 진짜인지 판정하는 방법.

            | 값 | 무엇을 보는가 | 200건에서 잡는 최소 하락 |
            |---|---|---|
            | `paired` (기본) | 케이스별 차이 (대응표본) | **2.0%p** |
            | `interval` | 두 실행의 신뢰구간 겹침 | 7.9%p |
            | `delta` | 하락폭만. 흔들림까지 잡아 세운다 | max_drop 그대로 |

            `paired`는 케이스별 점수가 양쪽에 있어야 쓸 수 있다. 없으면 조용히
            `interval`로 물러난다 -- 다른 저장소에서 온 요약도 받을 수 있어야 한다.
    """

    kind = "regression"
    METHODS = ("paired", "interval", "delta")

    def __init__(
        self,
        *,
        max_drop: float = 0.02,
        metrics: list[str] | None = None,
        method: str = "paired",
        require_separation: bool | None = None,
    ) -> None:
        self.max_drop = float(max_drop)
        self.metrics = metrics
        if require_separation is not None:
            # 이전 이름. False였다면 흔들림을 보지 말라는 뜻이었다.
            method = "paired" if require_separation else "delta"
        if method not in self.METHODS:
            raise ValueError(f"모르는 판정 방법: {method} (지원: {', '.join(self.METHODS)})")
        self.method = method

    def check(self, current: dict[str, Any], baseline: dict[str, Any]) -> tuple[list, list]:
        now = current.get("totals") or {}
        before = (baseline or {}).get("totals") or {}
        if not before:
            return [_no_baseline("regression")], []

        names = self.metrics or before.get("scorers") or now.get("scorers") or []
        bad: list[GateViolation] = []
        warn: list[GateViolation] = []

        for metric in names:
            new, old = _num(now.get(metric)), _num(before.get(metric))
            if new is None or old is None:
                continue
            drop = old - new
            if drop <= self.max_drop:
                continue

            detail = f"{metric} {old:.4f} -> {new:.4f} ({drop:.4f} 하락, 허용 {self.max_drop})"
            real, why = self._is_real(current, baseline, metric, now, before)
            target = bad if real else warn
            target.append(
                GateViolation(
                    kind="regression",
                    metric=metric,
                    limit=self.max_drop,
                    actual=round(drop, 4),
                    message=detail + why,
                )
            )
        return bad, warn

    def _is_real(self, current, baseline, metric, now, before) -> tuple[bool, str]:
        """이 하락이 흔들림으로 설명되지 않는가, 그리고 왜 그렇게 판단했는가."""
        if self.method == "delta":
            return True, ""

        if self.method == "paired":
            paired = paired_change(current, baseline, metric)
            if paired is not None:
                _, n, separated = paired
                if separated:
                    return True, f" -- 같은 케이스 {n}건을 짝지어 봐도 하락이 남는다"
                return False, (
                    f" -- 다만 같은 케이스 {n}건을 짝지어 보면 이 정도 차이는 "
                    "흔들림과 구별되지 않는다."
                )

        if overlaps(now.get(f"{metric}_ci95"), before.get(f"{metric}_ci95")):
            return False, (
                " -- 다만 두 실행의 신뢰구간이 겹친다. "
                "회귀인지 흔들림인지 이 표본으로는 말할 수 없다."
            )
        return True, ""


class DriftGate:
    """비교의 전제가 유지되는가.

    골든셋이 바뀐 채로 점수를 비교하면 그 비교는 거짓말이다. 프롬프트나 모델이
    바뀐 것은 보통 의도한 일이지만, 그때 점수가 움직였다면 원인이 거기 있다는
    뜻이므로 **말은 해 줘야 한다.**

    정책: `block`(비교 거부, exit 2) · `error`(위반) · `warn`(통과+경고) · `off`.
    """

    kind = "drift"

    def __init__(self, spec: dict[str, Any] | None = None) -> None:
        self.policy = {**DEFAULT_DRIFT, **(spec or {})}

    def check(self, current: dict[str, Any], baseline: dict[str, Any]) -> tuple[list, list]:
        if not baseline:
            return [_no_baseline("drift")], []

        bad: list[GateViolation] = []
        warn: list[GateViolation] = []
        for name in _DRIFT_FIELDS:
            policy = self.policy.get(name, "off")
            if policy == "off":
                continue
            new, old = _field(current, name), _field(baseline, name)
            if new == old or old is None:
                continue

            message = f"{name}이(가) 달라졌다: {old} -> {new}"
            if policy == "block":
                message += " -- 전제가 달라졌으므로 비교하지 않는다"
            violation = GateViolation(
                kind="contract" if policy == "block" else "drift",
                metric=name,
                limit=old,
                actual=new,
                message=message,
            )
            (warn if policy == "warn" else bad).append(violation)
        return bad, warn


class FlipGate:
    """평균은 그대로인데 다른 케이스가 깨진 경우를 잡는다.

    3개가 고쳐지고 3개가 깨지면 정확도는 한 자리도 안 움직인다. 그런데 그건
    "변화 없음"이 아니라 **모델이 다른 물건이 되었다**는 신호다.
    """

    kind = "flip"

    def __init__(self, *, max_newly_failing: int = 0) -> None:
        self.max_newly_failing = int(max_newly_failing)

    def check(self, current: dict[str, Any], baseline: dict[str, Any]) -> tuple[list, list]:
        failing = _flips(current, baseline, from_pass=True)
        if len(failing) <= self.max_newly_failing:
            return [], []
        shown = ", ".join(failing[:5]) + (" ..." if len(failing) > 5 else "")
        return [
            GateViolation(
                kind="flip",
                metric="newly_failing",
                limit=self.max_newly_failing,
                actual=len(failing),
                message=f"통과하던 {len(failing)}건이 실패로 뒤집혔다: {shown}",
            )
        ], []


# --------------------------------------------------------------------- 묶음


class CompositeGate:
    """`core.Gate` 프로토콜 구현. 규칙들을 순서대로 돌리고 하나로 접는다."""

    def __init__(self, rules: list[Any]) -> None:
        self.rules = rules

    def evaluate(self, current: dict[str, Any], baseline: dict[str, Any]) -> GateResult:
        violations: list[GateViolation] = []
        warnings: list[GateViolation] = []
        for rule in self.rules:
            bad, warn = rule.check(current, baseline or {})
            violations.extend(bad)
            warnings.extend(warn)

        return GateResult(
            passed=not violations,
            violations=violations,
            warnings=warnings,
            newly_failing=_flips(current, baseline, from_pass=True),
            newly_passing=_flips(current, baseline, from_pass=False),
        )


def build_gate(spec: dict[str, Any] | None) -> CompositeGate:
    """설정 파일의 `gate:` 블록 -> 게이트.

    비어 있으면 규칙 없는 게이트가 나온다 -- 항상 통과한다. 게이트를 안 걸었으면
    안 걸린 것이지, 실패가 아니다.
    """
    spec = spec or {}
    rules: list[Any] = []

    if spec.get("threshold"):
        rules.append(ThresholdGate(spec["threshold"], strict=bool(spec.get("strict", False))))
    if spec.get("slice"):
        rules.append(SliceGate(spec["slice"]))
    if spec.get("drift") is not None or spec.get("baseline"):
        rules.append(DriftGate(spec.get("drift")))
    if spec.get("regression") is not None:
        cfg = spec["regression"] if isinstance(spec["regression"], dict) else {}
        rules.append(RegressionGate(**cfg))
    if spec.get("newly_failing") is not None:
        cfg = spec["newly_failing"]
        limit = cfg.get("max", 0) if isinstance(cfg, dict) else cfg
        rules.append(FlipGate(max_newly_failing=int(limit)))

    return CompositeGate(rules)


def _limits(limits: Any) -> list[tuple[str, float]]:
    if not isinstance(limits, dict):
        return [("min", float(limits))]  # exact_match: 0.9 -- 짧게 쓰고 싶을 때
    return [(bound, float(limits[bound])) for bound in ("min", "max") if bound in limits]


def _no_baseline(kind: str) -> GateViolation:
    return GateViolation(
        kind="contract",
        metric=kind,
        message=(
            f"{kind} 판정을 걸었는데 비교할 베이스라인이 없다 -- "
            "mproc baseline promote로 지정한다"
        ),
    )


def _flips(current: dict[str, Any], baseline: dict[str, Any], *, from_pass: bool) -> list[str]:
    now = (current or {}).get("case_pass") or {}
    before = (baseline or {}).get("case_pass") or {}
    return sorted(
        cid for cid, was in before.items() if was is from_pass and now.get(cid) is (not from_pass)
    )
