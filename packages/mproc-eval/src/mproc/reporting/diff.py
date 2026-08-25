"""실행 두 개를 나란히 놓는다.

숫자 두 개를 빼는 것은 쉽다. 어려운 것은 **그 차이가 의미 있는지 말하는 것**이다.
0.918과 0.915의 차이 0.003은, 구간이 ±0.025라면 아무 말도 하지 않는다.

그래서 delta 옆에 항상 "구간이 겹치는가"를 같이 적는다. 겹치면 `~` 표시가 붙는다 --
"움직인 것처럼 보이지만 이 표본으로는 말할 수 없다"는 뜻이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mproc.reporting._text import table

__all__ = ["MetricDelta", "RunDiff", "diff_runs", "format_diff"]

# 지표가 아니라 실행 정보라서 delta를 내도 뜻이 없는 것들.
_NOT_METRICS = frozenset(
    {"scorers", "by_tag", "cases", "records", "duration_s", "stopped_reason"}
)


@dataclass
class MetricDelta:
    metric: str
    baseline: float | None
    current: float | None
    delta: float | None = None
    overlapping: bool = False  # 두 신뢰구간이 겹치는가

    @property
    def meaningful(self) -> bool:
        """움직였고, 그 움직임이 흔들림으로 설명되지 않는가."""
        return bool(self.delta) and not self.overlapping


@dataclass
class RunDiff:
    baseline_id: str = ""
    current_id: str = ""
    metrics: list[MetricDelta] = field(default_factory=list)
    drift: list[tuple[str, Any, Any]] = field(default_factory=list)
    newly_failing: list[str] = field(default_factory=list)
    newly_passing: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(
            self.drift
            or self.newly_failing
            or self.newly_passing
            or any(m.meaningful for m in self.metrics)
        )


def _overlaps(a: Any, b: Any) -> bool:
    if not a or not b or len(a) != 2 or len(b) != 2:
        return False
    return a[0] <= b[1] and b[0] <= a[1]


def _numeric(totals: dict[str, Any]) -> dict[str, float]:
    return {
        k: float(v)
        for k, v in totals.items()
        if isinstance(v, (int, float))
        and not isinstance(v, bool)
        and k not in _NOT_METRICS
        and not k.endswith("_ci95")
    }


def diff_runs(baseline: dict[str, Any], current: dict[str, Any]) -> RunDiff:
    """요약 두 개 -> 차이.

    지표는 **양쪽 합집합**으로 본다. 한쪽에만 있는 지표는 채점자를 넣거나 뺐다는
    뜻이고, 그 사실 자체가 diff에서 보여야 할 정보다.
    """
    before = _numeric((baseline or {}).get("totals") or {})
    after = _numeric((current or {}).get("totals") or {})
    b_totals = (baseline or {}).get("totals") or {}
    c_totals = (current or {}).get("totals") or {}

    metrics = []
    for name in sorted(set(before) | set(after)):
        old, new = before.get(name), after.get(name)
        metrics.append(
            MetricDelta(
                metric=name,
                baseline=old,
                current=new,
                delta=round(new - old, 4) if old is not None and new is not None else None,
                overlapping=_overlaps(c_totals.get(f"{name}_ci95"), b_totals.get(f"{name}_ci95")),
            )
        )

    drift = []
    for label, getter in (
        ("dataset_version", lambda s: (s.get("dataset") or {}).get("version")),
        ("prompt_version", lambda s: s.get("prompt_version")),
        ("model", lambda s: (s.get("provider") or {}).get("model")
         or (s.get("provider") or {}).get("id")),
        ("code_version", lambda s: s.get("code_version")),
    ):
        old, new = getter(baseline or {}), getter(current or {})
        if old != new:
            drift.append((label, old, new))

    b_pass = (baseline or {}).get("case_pass") or {}
    c_pass = (current or {}).get("case_pass") or {}
    return RunDiff(
        baseline_id=(baseline or {}).get("run_id", ""),
        current_id=(current or {}).get("run_id", ""),
        metrics=metrics,
        drift=drift,
        newly_failing=sorted(c for c, ok in b_pass.items() if ok and c_pass.get(c) is False),
        newly_passing=sorted(c for c, ok in b_pass.items() if not ok and c_pass.get(c) is True),
    )


def format_diff(diff: RunDiff, *, limit_cases: int = 10) -> str:
    """터미널용 텍스트."""
    lines = [f"{diff.baseline_id}  ->  {diff.current_id}", ""]

    if diff.drift:
        lines.append("  전제가 달라진 것")
        for name, old, new in diff.drift:
            lines.append(f"    {name}: {old} -> {new}")
        lines.append("")

    rows = []
    for m in diff.metrics:
        if m.delta is None:
            side = "빠짐" if m.current is None else "새로 생김"
            value = m.baseline if m.current is None else m.current
            rows.append([m.metric, _fmt(value), "", side])
            continue
        mark = "~" if m.overlapping and m.delta else ("" if m.delta == 0 else "*")
        rows.append([m.metric, _fmt(m.baseline), _fmt(m.current), f"{m.delta:+.4f} {mark}"])

    body = table(["지표", "기준", "현재", "차이"], rows, right={1, 2, 3})
    lines += ["  " + row for row in body.splitlines()]

    if any(m.overlapping and m.delta for m in diff.metrics):
        lines += ["", "  ~ 신뢰구간이 겹친다 -- 움직였다고 말할 수 없다."]

    for label, cases in (
        ("실패로 뒤집힘", diff.newly_failing),
        ("통과로 뒤집힘", diff.newly_passing),
    ):
        if not cases:
            continue
        shown = ", ".join(cases[:limit_cases])
        more = f" (외 {len(cases) - limit_cases}건)" if len(cases) > limit_cases else ""
        lines += ["", f"  {label} {len(cases)}건: {shown}{more}"]

    if not diff.changed:
        lines += ["", "  의미 있는 변화 없음."]
    return "\n".join(lines)


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    if abs(value) >= 100 or float(value).is_integer():
        return f"{value:,.0f}"
    return f"{value:.4f}"
