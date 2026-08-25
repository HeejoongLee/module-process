"""실행들을 한 표에 세운다.

"어느 설정이 제일 나은가"는 결국 표 하나로 답해야 하는 질문이다. 다만 **점수만
있는 표는 위험하다** — 0.918과 0.915 중 위에 있는 쪽이 이긴 것처럼 보이기
때문이다. 그래서 신뢰구간을 같은 칸에 붙인다. 구간이 겹치면 순위는 취향이다.
"""

from __future__ import annotations

from typing import Any

from mproc.reporting._text import table

__all__ = ["leaderboard", "rank"]

_DEFAULT_EXTRA = ("cost_usd", "p95_latency_ms")


def rank(summaries: list[dict[str, Any]], metric: str) -> list[dict[str, Any]]:
    """지표가 높은 순. 지표가 없는 실행은 뒤로 민다."""
    return sorted(
        summaries,
        key=lambda s: (s.get("totals") or {}).get(metric, float("-inf")),
        reverse=True,
    )


def leaderboard(
    summaries: list[dict[str, Any]],
    *,
    metric: str | None = None,
    extra: tuple[str, ...] = _DEFAULT_EXTRA,
) -> str:
    """요약 목록 -> 텍스트 표.

    Args:
        metric: 정렬 기준. 생략하면 첫 실행의 첫 채점자를 쓰고, 그것도 없으면
            시간순(=run_id 순)으로 둔다.
    """
    if not summaries:
        return "실행 기록이 없다."

    metric = metric or _pick_metric(summaries)
    ordered = rank(summaries, metric) if metric else summaries

    headers = ["실행 ID", "이름"]
    if metric:
        headers += [metric, "신뢰구간 95%"]
    headers += ["케이스"] + [name for name in extra if _has(summaries, name)]

    rows = []
    for s in ordered:
        totals = s.get("totals") or {}
        row = [s.get("run_id", "?"), s.get("name", "-")]
        if metric:
            value = totals.get(metric)
            ci = totals.get(f"{metric}_ci95")
            row += [
                f"{value:.4f}" if isinstance(value, (int, float)) else "-",
                f"[{ci[0]:.3f}, {ci[1]:.3f}]" if ci else "-",
            ]
        row.append(str(totals.get("records", s.get("dataset", {}).get("size", "?"))))
        row += [_fmt(name, totals.get(name)) for name in extra if _has(summaries, name)]
        rows.append(row)

    right = {i for i in range(len(headers)) if i >= 2}
    return table(headers, rows, right=right)


def _pick_metric(summaries: list[dict[str, Any]]) -> str | None:
    for s in summaries:
        scorers = (s.get("totals") or {}).get("scorers") or []
        if scorers:
            return scorers[0]
    return None


def _has(summaries: list[dict[str, Any]], name: str) -> bool:
    return any(name in (s.get("totals") or {}) for s in summaries)


def _fmt(name: str, value: Any) -> str:
    if value is None:
        return "-"
    if name == "cost_usd":
        return f"${value:.4f}"
    if name.endswith("_ms"):
        return f"{value:,.0f}ms"
    return f"{value:.4f}" if isinstance(value, float) else str(value)
