"""페이크 — 다른 패키지 없이 자기 테스트를 돌리기 위한 최소 도구.

`mproc-runner`의 테스트는 `mproc-providers`를 설치하지 않고도 전부 통과해야 한다.
**이것이 경계가 살아 있다는 증거다.**
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from typing import Any

from mproc.core.types import GenParams, MediaRef, ModelRequest, ModelResponse, TestCase, Usage

__all__ = ["FakeProvider", "make_case", "make_request", "make_response"]


class FakeProvider:
    """`Provider` 프로토콜을 만족하는 가짜 모델.

    ```python
    p = FakeProvider(responses=["A", "B"], latency_ms=5)
    p = FakeProvider(raises=[RateLimitError(), None])   # 재시도 로직 테스트용
    ```

    Args:
        responses: 순서대로 돌려줄 텍스트. 다 쓰면 처음으로 돌아간다(순환).
        raises: 호출 회차별로 던질 예외. `None`이면 정상 응답.
            `responses`보다 우선한다. 다 쓰면 이후로는 던지지 않는다.
        latency_ms: 응답에 **기록될** 지연. 실제로 기다리지는 않는다.
        sleep: True면 `latency_ms`만큼 실제로 await 한다. 동시성 테스트용.
        cost_per_call: 호출 1회당 달러. 예산 상한 테스트용.
        respond: 요청을 보고 답을 만드는 함수. 주면 `responses`보다 우선한다.
            **호출 순서와 무관하게 같은 요청에 같은 답**이 나오므로,
            동시 실행 중에도 결과가 흔들리지 않는다. 파이프라인 전체를 돌려볼 때 쓴다.
    """

    def __init__(
        self,
        responses: Sequence[str] | str = ("ok",),
        *,
        raises: Sequence[BaseException | None] = (),
        latency_ms: int = 0,
        sleep: bool = False,
        cost_per_call: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        id: str = "fake",
        finish_reason: str | None = "end_turn",
        respond: Callable[[ModelRequest], str] | None = None,
    ) -> None:
        self.id = id
        self.responses: list[str] = [responses] if isinstance(responses, str) else list(responses)
        if not self.responses:
            raise ValueError("responses는 비어 있을 수 없다")
        self.raises = list(raises)
        self.latency_ms = latency_ms
        self.sleep = sleep
        self.cost_per_call = cost_per_call
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.finish_reason = finish_reason
        self.respond = respond
        self.calls: list[ModelRequest] = []
        """받은 요청 전부. 테스트에서 "무엇을 몇 번 보냈나"를 검증하는 근거."""

    @property
    def call_count(self) -> int:
        return len(self.calls)

    async def generate(self, req: ModelRequest) -> ModelResponse:
        n = len(self.calls)
        self.calls.append(req)

        if n < len(self.raises):
            exc = self.raises[n]
            if exc is not None:
                raise exc

        if self.sleep and self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000)

        text = self.respond(req) if self.respond else self.responses[n % len(self.responses)]
        usage = Usage(input_tokens=self.input_tokens, output_tokens=self.output_tokens)
        return ModelResponse(
            text=text,
            usage=usage,
            cost_usd=self.cost_per_call,
            latency_ms=self.latency_ms,
            finish_reason=self.finish_reason,
            provider_meta={"provider": self.id, "call": n},
        )

    def estimate_cost(self, usage: Usage) -> float:
        return self.cost_per_call


# --------------------------------------------------------------------------
# 픽스처 빌더 — 테스트에서 한 줄로 만들기
# --------------------------------------------------------------------------


def make_case(
    id: str = "c1",
    inputs: dict[str, Any] | None = None,
    expected: Any | None = None,
    *,
    media: list[MediaRef] | None = None,
    tags: list[str] | None = None,
    **meta: Any,
) -> TestCase:
    return TestCase(
        id=id,
        inputs=inputs or {},
        expected=expected,
        media=media or [],
        tags=tags or [],
        meta=meta,
    )


def make_request(prompt: str = "질문", **kw: Any) -> ModelRequest:
    params = kw.pop("params", None) or GenParams()
    return ModelRequest(prompt=prompt, params=params, **kw)


def make_response(
    text: str = "답",
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    image_tokens: int = 0,
    **kw: Any,
) -> ModelResponse:
    usage = Usage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        image_tokens=image_tokens,
    )
    return ModelResponse(text=text, usage=usage, **kw)
