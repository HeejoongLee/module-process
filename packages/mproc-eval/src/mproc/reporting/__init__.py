"""mproc.reporting — 리더보드 · 실행 간 diff · HTML 리포트.

| 함수 | 답하는 질문 |
|---|---|
| `leaderboard(summaries)` | 어느 설정이 제일 나은가 (구간까지 같이 본다) |
| `diff_runs(before, after)` | 무엇이 달라졌는가, 그 차이가 의미 있는가 |
| `render_report(summary, ...)` | 왜 막혔는가 — 사람이 읽을 한 장 |

만드는 HTML은 **바깥을 부르지 않는다.** CDN도 폰트도 없다.
3주 뒤 인터넷 없이 열어도 똑같이 보여야 한다.

`mproc.core`만 import 한다. 저장소도 집계도 게이트도 모른다 --
받는 것은 `experiments.summary`가 만든 딕셔너리뿐이다.
"""

from mproc.reporting.diff import MetricDelta, RunDiff, diff_runs, format_diff
from mproc.reporting.html import render_report
from mproc.reporting.leaderboard import leaderboard, rank

__all__ = [
    "leaderboard",
    "rank",
    "diff_runs",
    "format_diff",
    "RunDiff",
    "MetricDelta",
    "render_report",
]
