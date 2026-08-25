"""실행 하나를 사람이 읽을 수 있는 한 장으로.

CI가 뱉는 exit code는 "막혔다"까지만 말한다. **왜 막혔는지**는 사람이 봐야 하고,
그 사람은 보통 터미널이 아니라 브라우저를 연다.

만드는 파일은 **바깥을 부르지 않는다** — CDN도, 폰트도, 이미지도. 3주 뒤에
인터넷 없이 열어도 똑같이 보여야 하고, 사내망에 그대로 올릴 수 있어야 한다.
"""

from __future__ import annotations

from html import escape
from typing import Any

from mproc.reporting.diff import RunDiff, diff_runs

__all__ = ["render_report"]

_CSS = """
:root{--bg:#fff;--fg:#1a1a1a;--dim:#6b7280;--line:#e5e7eb;--card:#f9fafb;
--ok:#047857;--bad:#b91c1c;--warn:#b45309;--accent:#1d4ed8}
@media (prefers-color-scheme:dark){:root{--bg:#111214;--fg:#e8e8ea;--dim:#9ca3af;
--line:#2b2d31;--card:#191b1f;--ok:#34d399;--bad:#f87171;--warn:#fbbf24;--accent:#93c5fd}}
*{box-sizing:border-box}
body{margin:0;padding:2rem 1.25rem 4rem;background:var(--bg);color:var(--fg);
font:15px/1.65 -apple-system,'Segoe UI','Malgun Gothic',sans-serif}
main{max-width:960px;margin:0 auto}
h1{font-size:1.5rem;margin:0 0 .25rem}
h2{font-size:1.05rem;margin:2.5rem 0 .75rem;padding-bottom:.4rem;
border-bottom:1px solid var(--line)}
.sub{color:var(--dim);font-size:.85rem;margin:0 0 1.5rem}
.verdict{padding:.9rem 1.1rem;border-radius:8px;font-weight:600;
margin:0 0 1.5rem;border-left:4px solid}
.verdict.pass{background:color-mix(in srgb,var(--ok) 12%,transparent);
border-color:var(--ok);color:var(--ok)}
.verdict.fail{background:color-mix(in srgb,var(--bad) 12%,transparent);
border-color:var(--bad);color:var(--bad)}
.verdict.block{background:color-mix(in srgb,var(--warn) 12%,transparent);
border-color:var(--warn);color:var(--warn)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.75rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:.8rem .9rem}
.card .k{color:var(--dim);font-size:.75rem;text-transform:uppercase;letter-spacing:.04em}
.card .v{font-size:1.35rem;font-weight:650;margin-top:.15rem}
.card .ci{color:var(--dim);font-size:.75rem;font-variant-numeric:tabular-nums}
.wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{text-align:left;padding:.45rem .7rem;border-bottom:1px solid var(--line);
white-space:nowrap}
th{color:var(--dim);font-weight:600;font-size:.78rem}
td.n{text-align:right;font-variant-numeric:tabular-nums}
ul{margin:.4rem 0;padding-left:1.2rem}
li{margin:.3rem 0}
.bad{color:var(--bad)}.ok{color:var(--ok)}.warn{color:var(--warn)}.dim{color:var(--dim)}
code{background:var(--card);border:1px solid var(--line);border-radius:4px;
padding:.1rem .35rem;font-size:.85em}
.bar{height:6px;border-radius:3px;background:var(--line);overflow:hidden;margin-top:.35rem}
.bar>i{display:block;height:100%;background:var(--accent)}
footer{margin-top:3rem;color:var(--dim);font-size:.78rem}
"""

_HEADLINE = {
    0: ("pass", "통과 — 배포를 막지 않는다"),
    1: ("fail", "막혔다 — 아래 위반을 보라"),
    2: ("block", "비교 불가 — 판정하지 않았다"),
}


def render_report(
    summary: dict[str, Any],
    *,
    baseline: dict[str, Any] | None = None,
    gate: Any = None,
    records: Any = None,
    title: str | None = None,
) -> str:
    """요약(+베이스라인+게이트 결과) -> 자체 완결 HTML 문자열."""
    totals = summary.get("totals") or {}
    name = title or f"{summary.get('name', 'run')} · {summary.get('run_id', '')}"
    parts: list[str] = [
        "<!doctype html>",
        '<html lang="ko"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>{escape(name)}</title><style>{_CSS}</style></head><body><main>",
        f"<h1>{escape(name)}</h1>",
        f'<p class="sub">{_meta_line(summary)}</p>',
    ]

    if gate is not None:
        parts.append(_gate_block(gate))

    parts += ["<h2>지표</h2>", _score_cards(totals), _run_table(totals)]

    if totals.get("by_tag"):
        parts += [
            "<h2>슬라이스</h2>",
            '<p class="sub">평균은 문제를 숨긴다. 나쁜 슬라이스가 위에 온다.</p>',
            _slice_table(totals),
        ]

    if baseline:
        parts += ["<h2>베이스라인과의 차이</h2>", _diff_block(diff_runs(baseline, summary))]

    failed = _failed_cases(records)
    if failed:
        parts += [
            "<h2>실패한 케이스</h2>",
            f'<p class="sub">{len(failed)}건. 앞의 20건만 보인다.</p>',
            _cases_table(failed[:20]),
        ]

    parts += [
        "<footer>mproc report — 이 파일은 바깥을 부르지 않는다. "
        "그대로 복사해 어디서든 열 수 있다.</footer>",
        "</main></body></html>",
    ]
    return "\n".join(parts)


# --------------------------------------------------------------------- 조각들


def _model(provider: dict[str, Any]) -> str:
    return str(provider.get("model") or provider.get("id") or "?")


def _meta_line(summary: dict[str, Any]) -> str:
    provider = summary.get("provider") or {}
    dataset = summary.get("dataset") or {}
    bits = [
        f"데이터셋 <code>{escape(str(dataset.get('name', '?')))} "
        f"{escape(str(dataset.get('version', '?')))}</code>",
        f"프로바이더 <code>{escape(str(_model(provider)))}</code>",
        f"프롬프트 <code>{escape(str(summary.get('prompt_version') or '-'))}</code>",
        f"코드 <code>{escape(str(summary.get('code_version') or '-'))}</code>",
    ]
    if summary.get("finished_at"):
        bits.append(escape(str(summary["finished_at"])))
    return " · ".join(bits)


def _gate_block(gate: Any) -> str:
    code = getattr(gate, "exit_code", 1)
    css, headline = _HEADLINE.get(code, _HEADLINE[1])
    out = [f'<div class="verdict {css}">{escape(headline)}</div>']

    if getattr(gate, "violations", None):
        out.append("<h2>위반</h2><ul>")
        for v in gate.violations:
            out.append(f'<li class="bad"><b>[{escape(v.kind)}]</b> {escape(v.message)}</li>')
        out.append("</ul>")

    if getattr(gate, "warnings", None):
        out.append("<h2>경고 — 막지는 않았다</h2><ul>")
        for v in gate.warnings:
            out.append(f'<li class="warn"><b>[{escape(v.kind)}]</b> {escape(v.message)}</li>')
        out.append("</ul>")
    return "\n".join(out)


def _score_cards(totals: dict[str, Any]) -> str:
    cards = []
    for name in totals.get("scorers") or []:
        value = totals.get(name)
        if not isinstance(value, (int, float)):
            continue
        ci = totals.get(f"{name}_ci95")
        span = f'<div class="ci">95% [{ci[0]:.3f}, {ci[1]:.3f}]</div>' if ci else ""
        width = max(0.0, min(1.0, float(value))) * 100
        cards.append(
            f'<div class="card"><div class="k">{escape(name)}</div>'
            f'<div class="v">{value:.4f}</div>{span}'
            f'<div class="bar"><i style="width:{width:.1f}%"></i></div></div>'
        )
    return f'<div class="cards">{"".join(cards)}</div>' if cards else ""


_RUN_ROWS = [
    ("케이스", "records", "{:,.0f}"),
    ("호출 실패", "failed", "{:,.0f}"),
    ("파싱 실패율", "parse_failure_rate", "{:.3f}"),
    ("캐시 적중률", "cache_hit_rate", "{:.3f}"),
    ("p50 지연", "p50_latency_ms", "{:,.0f}ms"),
    ("p95 지연", "p95_latency_ms", "{:,.0f}ms"),
    ("p99 지연", "p99_latency_ms", "{:,.0f}ms"),
    ("비용", "cost_usd", "${:,.4f}"),
    ("입력 토큰", "input_tokens", "{:,.0f}"),
    ("출력 토큰", "output_tokens", "{:,.0f}"),
]


def _run_table(totals: dict[str, Any]) -> str:
    rows = []
    for label, key, fmt in _RUN_ROWS:
        value = totals.get(key)
        if not isinstance(value, (int, float)):
            continue
        rows.append(f"<tr><td>{escape(label)}</td><td class=\"n\">{fmt.format(value)}</td></tr>")
    if not rows:
        return ""
    return f'<div class="wrap"><table>{"".join(rows)}</table></div>'


def _slice_table(totals: dict[str, Any]) -> str:
    scorers = [s for s in (totals.get("scorers") or [])]
    head = "".join(f'<th class="n">{escape(s)}</th>' for s in scorers)
    by_tag = totals["by_tag"]
    metric = scorers[0] if scorers else None
    ordered = sorted(
        by_tag.items(),
        key=lambda kv: kv[1].get(metric, 1.0) if metric else 0,
    )

    rows = []
    for tag, stats in ordered:
        cells = "".join(
            f'<td class="n">{stats[s]:.4f}</td>' if isinstance(stats.get(s), (int, float))
            else '<td class="n dim">-</td>'
            for s in scorers
        )
        rows.append(
            f"<tr><td>{escape(str(tag))}</td>"
            f'<td class="n dim">{stats.get("n", 0)}</td>{cells}</tr>'
        )
    return (
        '<div class="wrap"><table><thead><tr><th>태그</th>'
        f'<th class="n">n</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    )


def _diff_block(diff: RunDiff) -> str:
    out = [f'<p class="sub"><code>{escape(diff.baseline_id)}</code> → '
           f'<code>{escape(diff.current_id)}</code></p>']

    if diff.drift:
        out.append("<ul>")
        for name, old, new in diff.drift:
            out.append(
                f'<li class="warn">{escape(name)}: <code>{escape(str(old))}</code> → '
                f"<code>{escape(str(new))}</code></li>"
            )
        out.append("</ul>")

    rows = []
    for m in diff.metrics:
        if m.delta is None:
            rows.append(
                f'<tr><td>{escape(m.metric)}</td><td class="n">{_num(m.baseline)}</td>'
                f'<td class="n">{_num(m.current)}</td><td class="n dim">한쪽에만 있다</td></tr>'
            )
            continue
        css = "dim" if not m.meaningful else ("ok" if m.delta > 0 else "bad")
        note = " ~" if m.overlapping and m.delta else ""
        rows.append(
            f'<tr><td>{escape(m.metric)}</td><td class="n">{_num(m.baseline)}</td>'
            f'<td class="n">{_num(m.current)}</td>'
            f'<td class="n {css}">{m.delta:+.4f}{note}</td></tr>'
        )
    out.append(
        '<div class="wrap"><table><thead><tr><th>지표</th><th class="n">기준</th>'
        f'<th class="n">현재</th><th class="n">차이</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )
    if any(m.overlapping and m.delta for m in diff.metrics):
        out.append('<p class="sub">~ 신뢰구간이 겹친다 — 움직였다고 말할 수 없다.</p>')

    for label, cases, css in (
        ("실패로 뒤집힘", diff.newly_failing, "bad"),
        ("통과로 뒤집힘", diff.newly_passing, "ok"),
    ):
        if cases:
            shown = ", ".join(escape(c) for c in cases[:20])
            more = f" (외 {len(cases) - 20}건)" if len(cases) > 20 else ""
            out.append(f'<p class="{css}">{label} {len(cases)}건: {shown}{more}</p>')
    return "\n".join(out)


def _failed_cases(records: Any) -> list[Any]:
    if not records:
        return []
    out = []
    for r in records:
        parse_bad = r.parsed is not None and not r.parsed.ok
        score_bad = any(s.passed is False for s in r.scores)
        if r.response.error or parse_bad or score_bad:
            out.append(r)
    return out


def _cases_table(records: list[Any]) -> str:
    rows = []
    for r in records:
        if r.response.error:
            why = f'<span class="bad">호출 실패: {escape(str(r.response.error))}</span>'
        elif r.parsed is not None and not r.parsed.ok:
            why = f'<span class="bad">파싱 실패: {escape(str(r.parsed.error or ""))}</span>'
        else:
            failed = [s.scorer for s in r.scores if s.passed is False]
            why = f'<span class="bad">채점 실패: {escape(", ".join(failed))}</span>'
        rows.append(
            f"<tr><td><code>{escape(r.case_id)}</code></td>"
            f'<td class="dim">{escape(", ".join(r.tags)) or "-"}</td><td>{why}</td></tr>'
        )
    return (
        '<div class="wrap"><table><thead><tr><th>케이스</th><th>태그</th><th>이유</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    )


def _num(value: Any) -> str:
    if value is None:
        return "-"
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:.4f}"
