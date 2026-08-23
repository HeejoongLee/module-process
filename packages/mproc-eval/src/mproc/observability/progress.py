"""진행률 표시 — 4분짜리 실행에서 사람이 화면을 보고 있을 수 있게.

각 부품은 이 모듈을 모른다. 엔진은 `on_event` 콜백을 흘릴 뿐이고,
그걸 화면으로 만드는 일은 여기서 한다. **관측은 밖에서 붙인다.**
"""

from __future__ import annotations

import sys
import time
from typing import Any, TextIO

__all__ = ["Progress"]


class Progress:
    """한 줄짜리 진행 표시.

    ```
    [############--------]  312/500   62%
    동시 8건 · 경과 2분 41초 · 남은 시간 약 1분 40초
    캐시 히트 84 (27%) · 재시도 6 · 실패 0 · 누적 $2.51 / $5.00
    ```

    Args:
        stream: 출력 대상. 터미널이 아니면(로그 파일, CI) 한 줄 덮어쓰기를 하지 않는다.
    """

    def __init__(
        self,
        total: int,
        *,
        budget_usd: float | None = None,
        concurrency: int = 1,
        stream: TextIO | None = None,
        width: int = 20,
    ) -> None:
        self.total = total
        self.budget_usd = budget_usd
        self.concurrency = concurrency
        self.stream = stream or sys.stdout
        self.width = width
        self.started = time.monotonic()

        self.done = 0
        self.cache_hits = 0
        self.retries = 0
        self.failed = 0
        self.skipped = 0
        self.cost = 0.0
        self._last_draw = 0.0
        self._interactive = bool(getattr(self.stream, "isatty", lambda: False)())

    # 엔진의 on_event에 그대로 꽂는다
    def on_event(self, name: str, payload: dict[str, Any]) -> None:
        if name == "cache_hit":
            self.cache_hits += 1
        elif name == "retry":
            self.retries += 1
        elif name == "skip":
            self.skipped += 1
        elif name == "response":
            self.done += 1
            self.cost += float(payload.get("cost_usd") or 0.0)
            if payload.get("error"):
                self.failed += 1
            self.draw()

    def draw(self, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force and self._interactive and now - self._last_draw < 0.1:
            return
        self._last_draw = now

        seen = self.done + self.skipped
        pct = seen / self.total if self.total else 0.0
        filled = int(self.width * pct)
        bar = "#" * filled + "-" * (self.width - filled)
        elapsed = now - self.started
        line = f"[{bar}] {seen:>4}/{self.total}  {pct:>4.0%}  {_dur(elapsed)}"

        if self.done and seen < self.total:
            line += f"  남은 시간 약 {_dur(elapsed / seen * (self.total - seen))}"
        if self.cache_hits:
            line += f"  캐시 {self.cache_hits}"
        if self.retries:
            line += f"  재시도 {self.retries}"
        if self.failed:
            line += f"  실패 {self.failed}"
        if self.cost:
            line += f"  ${self.cost:.4f}"
            if self.budget_usd:
                line += f"/${self.budget_usd:.2f}"

        if self._interactive:
            self.stream.write("\r" + line.ljust(96)[:96])
        else:
            self.stream.write(line + "\n")
        self.stream.flush()

    def close(self) -> None:
        self.draw(force=True)
        if self._interactive:
            self.stream.write("\n")
        self.stream.flush()


def _dur(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}초"
    return f"{seconds // 60}분 {seconds % 60}초"
