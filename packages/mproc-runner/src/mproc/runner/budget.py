"""예산 상한 — 설정 실수로 10만 원이 나가는 일을 막는다.

**한도를 넘긴 응답도 버리지 않는다.** 이미 돈을 낸 결과다.
엔진은 그 응답까지 내보낸 뒤 새 요청을 멈추고, 진행 중인 것을 마저 거둔 다음 예외를 던진다.
"""

from __future__ import annotations

from dataclasses import dataclass

from mproc.core import BudgetExceeded, ModelResponse

__all__ = ["Budget"]


@dataclass
class Budget:
    max_usd: float | None = None
    max_requests: int | None = None
    max_output_tokens: int | None = None

    spent_usd: float = 0.0
    requests: int = 0
    output_tokens: int = 0

    def charge(self, resp: ModelResponse) -> None:
        """실제 지출을 기록한다. 여기서는 던지지 않는다."""
        if resp.from_cache:
            self.requests += 1
            return
        self.spent_usd += resp.cost_usd
        self.requests += 1
        self.output_tokens += resp.usage.output_tokens

    @property
    def exceeded(self) -> bool:
        return bool(self.reason)

    @property
    def reason(self) -> str:
        if self.max_usd is not None and self.spent_usd >= self.max_usd:
            return f"비용 ${self.spent_usd:.4f} ≥ 상한 ${self.max_usd:.2f}"
        if self.max_requests is not None and self.requests >= self.max_requests:
            return f"요청 {self.requests}건 ≥ 상한 {self.max_requests}건"
        if self.max_output_tokens is not None and self.output_tokens >= self.max_output_tokens:
            return f"출력 토큰 {self.output_tokens} ≥ 상한 {self.max_output_tokens}"
        return ""

    def raise_if_exceeded(self) -> None:
        if self.exceeded:
            raise BudgetExceeded(self.reason)
