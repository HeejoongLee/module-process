"""초당 요청 수 제한 — 토큰 버킷.

동시성 상한(`concurrency`)과 다르다. 동시성은 "한 번에 몇 개",
레이트리밋은 "초당 몇 개"다. 응답이 빠른 자체 호스팅 모델에서는
동시 8건이어도 초당 요청이 수십 건까지 오를 수 있다.
"""

from __future__ import annotations

import asyncio
import time

__all__ = ["RateLimiter"]


class RateLimiter:
    """Args:
        rps: 초당 허용 요청 수.
        burst: 순간적으로 몰아 쓸 수 있는 양. 기본은 rps와 같다.
    """

    def __init__(self, rps: float, burst: float | None = None) -> None:
        if rps <= 0:
            raise ValueError("rps는 0보다 커야 한다")
        self.rps = rps
        self.burst = burst if burst is not None else rps
        self._tokens = self.burst
        self._updated = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                self._tokens = min(self.burst, self._tokens + (now - self._updated) * self.rps)
                self._updated = now
                if self._tokens >= 1:
                    self._tokens -= 1
                    return
                wait = (1 - self._tokens) / self.rps
            await asyncio.sleep(wait)
