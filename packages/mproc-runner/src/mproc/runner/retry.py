"""재시도 정책.

핵심 구분은 하나다. **다시 걸면 될 것인가, 몇 번을 걸어도 똑같이 실패할 것인가.**

    429 (요청 과다)     → 기다렸다 다시 시도한다      ✓
    500 (서버 오류)     → 다시 시도한다              ✓
    타임아웃            → 다시 시도한다              ✓
    400 (잘못된 요청)   → 다시 시도해도 똑같이 실패   ✗ 즉시 포기하고 기록
    401 (인증 실패)     → 다시 시도해도 똑같이 실패   ✗ 즉시 포기하고 기록

`400`을 재시도하면 4번 실패하고 4배 느려질 뿐이다.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from mproc.core import TransientError

__all__ = ["RetryPolicy"]


@dataclass
class RetryPolicy:
    """Args:
        max_attempts: 첫 시도를 포함한 총 횟수. 1이면 재시도하지 않는다.
        retry_on: 예외 클래스 또는 HTTP 상태 코드(int)를 섞어 쓸 수 있다.
            클래스는 `isinstance`로, int는 예외의 `status_code`로 판단한다.
        base_delay_s: 지수 백오프의 첫 대기. 1회차 base, 2회차 base×2, …
        jitter: 켜면 0~계산된 대기 사이에서 무작위로 고른다.
            끄면 동시에 실패한 8건이 **동시에 재시도해서** 또 같이 실패한다.
        respect_retry_after: 예외에 `retry_after`(초)가 있으면 그 값을 우선한다.
            서버가 알려준 대기 시간이 우리 계산보다 정확하다.
    """

    max_attempts: int = 4
    retry_on: tuple[type[BaseException] | int, ...] = field(default=(TransientError,))
    base_delay_s: float = 0.5
    max_delay_s: float = 30.0
    jitter: bool = True
    respect_retry_after: bool = True

    def should_retry(self, exc: BaseException) -> bool:
        status = getattr(exc, "status_code", None)
        for rule in self.retry_on:
            if isinstance(rule, int):
                if status is not None and status == rule:
                    return True
            elif isinstance(exc, rule):
                return True
        return False

    def delay_for(self, attempt: int, exc: BaseException | None = None) -> float:
        """`attempt`는 방금 실패한 시도의 번호(1부터)."""
        if self.respect_retry_after and exc is not None:
            hinted = getattr(exc, "retry_after", None)
            if isinstance(hinted, (int, float)) and hinted >= 0:
                return min(float(hinted), self.max_delay_s)
        delay = min(self.base_delay_s * (2 ** (attempt - 1)), self.max_delay_s)
        return random.uniform(0, delay) if self.jitter else delay
