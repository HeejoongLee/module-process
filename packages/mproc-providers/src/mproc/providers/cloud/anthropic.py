"""Anthropic API 어댑터.

```python
# pip install mproc-providers[anthropic]
from mproc.core import ModelRequest, GenParams
from mproc.providers.cloud import AnthropicProvider

p = AnthropicProvider(model="claude-sonnet-5", api_key=...)
r = await p.generate(ModelRequest(prompt="요약해줘: ...", params=GenParams(temperature=0)))
print(r.text, r.usage.output_tokens, r.cost_usd, r.latency_ms)
```

## 알아둘 것 두 가지

**1. 재시도는 여기서 하지 않는다.** SDK의 `max_retries`를 0으로 두고 만든다.
재시도·백오프·예산은 `runner`의 일이고, 두 겹으로 재시도하면 실제 호출 수가
설정의 곱이 되어 비용 예측이 깨진다.

**2. 최신 모델은 `temperature`·`top_p`를 받지 않는다.**
Fable 5 · Opus 5 · Opus 4.8/4.7 · Sonnet 5에서는 이 파라미터가 제거되어 **400을 낸다.**
`GenParams.temperature`의 기본값이 0.0이므로 그대로 보내면 전부 실패한다.
그래서 이 어댑터는 지원하지 않는 모델에는 보내지 않고, **무엇을 뺐는지**
`provider_meta.dropped_params`에 남긴다 — 조용히 버리면 재현이 불가능해진다.
"""

from __future__ import annotations

import base64
import logging
from typing import Any

from mproc.core import GenParams, MediaPayload, ModelRequest, Usage
from mproc.providers.base import BaseProvider, Pricing, RawResult

__all__ = ["AnthropicProvider", "MODEL_PRICING", "SAMPLING_REMOVED"]

log = logging.getLogger("mproc.providers.anthropic")

# 100만 토큰당 달러. 2026-06 기준 1st-party API 요금.
# Sonnet 5는 2026-08-31까지 도입가($2/$10)가 적용되지만 정가로 계산한다 —
# 예산 상한은 과소 추정보다 과대 추정이 안전하다.
MODEL_PRICING: dict[str, Pricing] = {
    "claude-fable-5": Pricing(10.0, 50.0),
    "claude-mythos-5": Pricing(10.0, 50.0),
    "claude-opus-5": Pricing(5.0, 25.0),
    "claude-opus-4-8": Pricing(5.0, 25.0),
    "claude-opus-4-7": Pricing(5.0, 25.0),
    "claude-opus-4-6": Pricing(5.0, 25.0),
    "claude-sonnet-5": Pricing(3.0, 15.0),
    "claude-sonnet-4-6": Pricing(3.0, 15.0),
    "claude-haiku-4-5": Pricing(1.0, 5.0),
}

# 이 모델들은 temperature/top_p/top_k를 보내면 400을 낸다.
SAMPLING_REMOVED = frozenset(
    {
        "claude-fable-5",
        "claude-mythos-5",
        "claude-opus-5",
        "claude-opus-4-8",
        "claude-opus-4-7",
        "claude-sonnet-5",
    }
)

DEFAULT_MODEL = "claude-opus-5"


class AnthropicProvider(BaseProvider):
    """Args:
        model: 모델 ID. 날짜 접미사를 붙이지 않는다 (`claude-sonnet-5`가 완전한 ID다).
        api_key: 생략하면 SDK가 환경에서 찾는다(`ANTHROPIC_API_KEY` 또는 로그인 프로필).
        pricing: 단가를 직접 준다. 모르는 모델은 이걸 주지 않으면 비용이 0으로 계산된다.
        client: `messages.create`를 가진 무엇이든. 테스트에서 스텁을 꽂는 자리이자,
            SDK 없이도 이 어댑터를 시험할 수 있게 하는 문이다.
        timeout_s: 한 번의 호출을 기다리는 시간.
        max_tokens: `GenParams.max_tokens`가 기본값일 때 대신 쓸 값. None이면 요청 값을 쓴다.
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        api_key: str | None = None,
        pricing: Pricing | None = None,
        client: Any = None,
        timeout_s: float = 600.0,
        base_url: str | None = None,
        max_tokens: int | None = None,
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        self.model = model
        self.id = "cloud.anthropic:" + model
        self.max_tokens = max_tokens
        self.extra_body = dict(extra_body or {})
        self.supports_sampling = model not in SAMPLING_REMOVED

        if pricing is not None:
            self.pricing = pricing
        elif model in MODEL_PRICING:
            self.pricing = MODEL_PRICING[model]
        else:
            self.pricing = Pricing.unknown()
            log.warning(
                "%s의 단가를 모른다. 비용이 0으로 계산되고 예산 상한이 동작하지 않는다. "
                "pricing=Pricing(입력가, 출력가)를 넘겨라.",
                model,
            )

        self._client = client if client is not None else self._make_client(
            api_key=api_key, timeout_s=timeout_s, base_url=base_url
        )

    # ------------------------------------------------------------------ 준비

    @staticmethod
    def _make_client(*, api_key: str | None, timeout_s: float, base_url: str | None) -> Any:
        try:
            from anthropic import AsyncAnthropic
        except ImportError as e:  # pragma: no cover - 설치 안내
            raise ImportError(
                "anthropic SDK가 없다. pip install 'mproc-providers[anthropic]'"
            ) from e

        kwargs: dict[str, Any] = {
            "timeout": timeout_s,
            # 재시도는 runner의 일이다. 두 겹으로 하면 실제 호출 수가 설정의 곱이 된다.
            "max_retries": 0,
        }
        if api_key is not None:
            kwargs["api_key"] = api_key
        if base_url is not None:
            kwargs["base_url"] = base_url
        return AsyncAnthropic(**kwargs)

    def key_fingerprint(self) -> str:
        """manifest에 남길 키 지문. **원문을 저장하면 그 순간 유출 사고가 된다.**"""
        key = getattr(self._client, "api_key", None) or ""
        return (key[:7] + "...") if key else "unknown"

    # ------------------------------------------------------------------ 호출

    def _content_blocks(self, req: ModelRequest) -> list[dict[str, Any]]:
        """이미지를 먼저, 텍스트를 나중에. 문서가 권장하는 순서다."""
        blocks: list[dict[str, Any]] = [self._image_block(m) for m in req.media]
        blocks.append({"type": "text", "text": req.prompt})
        return blocks

    @staticmethod
    def _image_block(m: MediaPayload) -> dict[str, Any]:
        if m.data is not None:
            return {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": m.mime,
                    "data": base64.standard_b64encode(m.data).decode("ascii"),
                },
            }
        if m.url:
            return {"type": "image", "source": {"type": "url", "url": m.url}}
        raise ValueError("MediaPayload에 data도 url도 없다")

    def _build_kwargs(self, req: ModelRequest) -> tuple[dict[str, Any], list[str]]:
        p: GenParams = req.params
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens or p.max_tokens,
            "messages": [{"role": "user", "content": self._content_blocks(req)}],
        }
        if req.system:
            kwargs["system"] = req.system
        if p.stop:
            kwargs["stop_sequences"] = list(p.stop)

        dropped: list[str] = []
        if self.supports_sampling:
            kwargs["temperature"] = p.temperature
            if p.top_p is not None:
                kwargs["top_p"] = p.top_p
        else:
            dropped.append("temperature")
            if p.top_p is not None:
                dropped.append("top_p")
        if p.seed is not None:
            dropped.append("seed")  # Anthropic API에는 seed가 없다

        kwargs.update(self.extra_body)
        kwargs.update(p.extra)  # 요청별 통과 — output_config, thinking, betas 등
        return kwargs, dropped

    async def _call(self, req: ModelRequest) -> RawResult:
        kwargs, dropped = self._build_kwargs(req)
        msg = await self._client.messages.create(**kwargs)

        text = "".join(
            getattr(b, "text", "") for b in msg.content if getattr(b, "type", None) == "text"
        )
        u = msg.usage
        usage = Usage(
            input_tokens=getattr(u, "input_tokens", 0) or 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0,
            cached_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        )

        meta: dict[str, Any] = {}
        if dropped:
            # 무엇을 뺐는지 남긴다. 조용히 버리면 3주 뒤에 재현이 불가능해진다.
            meta["dropped_params"] = dropped
        if getattr(msg, "stop_reason", None) == "refusal":
            meta["refusal"] = getattr(getattr(msg, "stop_details", None), "category", True)

        return RawResult(
            text=text,
            raw=_to_dict(msg),
            usage=usage,
            finish_reason=getattr(msg, "stop_reason", None),
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
            meta=meta,
        )

    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            result = close()
            if hasattr(result, "__await__"):
                await result


def _to_dict(msg: Any) -> dict[str, Any]:
    """API 원본을 통째로 남긴다 — 디버깅 생명줄.

    "왜 이 응답이 잘렸지?"는 가공된 텍스트로 알 수 없다.
    원본에 `stop_reason: max_tokens`가 찍혀 있어야 안다.
    """
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(msg, attr, None)
        if callable(fn):
            try:
                return fn(mode="json") if attr == "model_dump" else fn()
            except TypeError:
                return fn()
    return {"repr": repr(msg)}
