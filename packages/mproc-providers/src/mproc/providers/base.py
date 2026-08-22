"""모든 어댑터가 공유하는 계측 껍데기.

어떤 창구를 쓰든 `ModelResponse`의 필드가 **똑같이** 채워져야 한다.
그래야 설정 한 줄로 갈아끼울 수 있다. 그 약속을 지키는 곳이 여기다.

여기서 하는 일은 셋뿐이다.

1. 지연 측정 — 호출 직전/직후의 시계
2. 비용 환산 — 토큰 × 단가
3. 예외 번역 — SDK 예외 → `core`의 예외 (재시도 판단의 재료)

실제 호출은 서브클래스의 `_call`이 한다.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from mproc.core import (
    AuthError,
    ModelRequest,
    ModelResponse,
    ProviderError,
    RateLimitError,
    TimeoutError,
    TransientError,
    Usage,
)

__all__ = ["Pricing", "BaseProvider", "RawResult", "translate_exception"]

log = logging.getLogger("mproc.providers")

_MTOK = 1_000_000


@dataclass(frozen=True)
class Pricing:
    """100만 토큰당 달러.

    자체 호스팅이라 달러 비용이 0이어도 필드는 채운다(GPU-초 환산 옵션).

    Args:
        cache_read_per_mtok: 생략하면 입력가의 0.1배.
        cache_write_per_mtok: 생략하면 입력가의 1.25배.
        known: False면 "단가를 모른다"는 뜻. 비용이 0으로 계산되므로
            **예산 상한이 동작하지 않는다.** 모르는 모델에 대해 아는 척하지 않기 위한 표시다.
    """

    input_per_mtok: float = 0.0
    output_per_mtok: float = 0.0
    cache_read_per_mtok: float | None = None
    cache_write_per_mtok: float | None = None
    known: bool = True

    @classmethod
    def unknown(cls) -> Pricing:
        return cls(known=False)

    def cost(self, usage: Usage, cache_write_tokens: int = 0) -> float:
        if not self.known:
            return 0.0
        read = (
            self.cache_read_per_mtok
            if self.cache_read_per_mtok is not None
            else self.input_per_mtok * 0.1
        )
        write = (
            self.cache_write_per_mtok
            if self.cache_write_per_mtok is not None
            else self.input_per_mtok * 1.25
        )
        return (
            usage.input_tokens * self.input_per_mtok
            + usage.output_tokens * self.output_per_mtok
            + usage.cached_input_tokens * read
            + cache_write_tokens * write
        ) / _MTOK


@dataclass
class RawResult:
    """서브클래스의 `_call`이 돌려주는 것. 계측은 껍데기가 붙인다."""

    text: str
    raw: dict[str, Any] = field(default_factory=dict)
    usage: Usage = field(default_factory=Usage)
    finish_reason: str | None = None
    cache_write_tokens: int = 0
    meta: dict[str, Any] = field(default_factory=dict)
    ttft_ms: int | None = None


def translate_exception(exc: BaseException) -> BaseException:
    """SDK 예외 → core 예외.

    **SDK를 import 하지 않고** 클래스 이름과 `status_code`만 본다.
    그래야 SDK가 깔려 있지 않은 환경에서도, 테스트용 스텁으로도 같은 경로를 탄다.

    재시도 여부는 `runner`가 `TransientError`인지로만 판단한다 —
    프로바이더별 코드를 runner가 알 필요는 없다.
    """
    name = type(exc).__name__
    status = getattr(exc, "status_code", None)
    retry_after = getattr(exc, "retry_after", None)

    def carry(err: BaseException) -> BaseException:
        if retry_after is not None:
            err.retry_after = retry_after  # type: ignore[attr-defined]
        return err

    if "Timeout" in name:
        return carry(TimeoutError(str(exc) or name, status_code=status or 408))
    if "Connection" in name:
        return carry(TransientError(str(exc) or name, status_code=status))
    if status == 429 or "RateLimit" in name:
        return carry(RateLimitError(str(exc) or name, status_code=429))
    if status in (401, 403) or name in ("AuthenticationError", "PermissionDeniedError"):
        return carry(AuthError(str(exc) or name, status_code=status))
    if status is not None and (status >= 500 or status in (408, 409)):
        return carry(TransientError(str(exc) or name, status_code=status))
    if status is not None:
        # 4xx = 우리가 잘못 보낸 것. 다시 보내도 똑같이 실패한다.
        return carry(ProviderError(str(exc) or name, status_code=status))
    return carry(ProviderError(str(exc) or name))



class BaseProvider:
    """어댑터의 공통 껍데기. `core.Provider` 프로토콜을 만족한다.

    서브클래스는 `_call`만 구현하면 된다.
    """

    id: str = "provider"
    model: str = ""
    pricing: Pricing = Pricing.unknown()

    async def generate(self, req: ModelRequest) -> ModelResponse:
        started = time.perf_counter()
        try:
            result = await self._call(req)
        except Exception as e:  # noqa: BLE001 - 번역해서 다시 던진다. 판단은 runner가 한다
            raise translate_exception(e) from e
        latency_ms = int((time.perf_counter() - started) * 1000)

        meta = {"provider": self.id, "model": self.model}
        if not self.pricing.known:
            meta["pricing"] = "unknown"
        meta.update(result.meta)

        return ModelResponse(
            text=result.text,
            raw=result.raw,
            usage=result.usage,
            cost_usd=self.pricing.cost(result.usage, result.cache_write_tokens),
            latency_ms=latency_ms,
            ttft_ms=result.ttft_ms,
            finish_reason=result.finish_reason,
            provider_meta=meta,
        )

    def estimate_cost(self, usage: Usage) -> float:
        return self.pricing.cost(usage)

    def generate_sync(self, req: ModelRequest) -> ModelResponse:
        """async를 쓰지 않는 코드에서 부르는 통로.

        `providers`를 남이 쓰게 하려면 이 문이 있어야 한다(D7).
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.generate(req))
        raise RuntimeError("이미 이벤트 루프 안이다. generate_sync 대신 generate()를 쓴다")

    async def _call(self, req: ModelRequest) -> RawResult:
        raise NotImplementedError
