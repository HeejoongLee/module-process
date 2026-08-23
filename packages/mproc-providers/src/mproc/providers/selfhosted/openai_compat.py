"""OpenAI 호환 엔드포인트 — vLLM · TGI · LM Studio · Ollama.

자체 호스팅은 대부분 OpenAI 호환 API를 노출한다. 그래서 **어댑터 1개로 넷을 덮는다.**

    POST {base_url}/chat/completions
    {"model": ..., "messages": [...], "max_tokens": ...}

달러 비용이 0이어도 `cost_usd` 필드는 채운다. `gpu_usd_per_hour`를 주면
지연 시간으로 환산한다 — 자체 호스팅이 공짜라는 착각이 예산 감각을 망친다.
"""

from __future__ import annotations

import base64
from typing import Any

from mproc.core import GenParams, MediaPayload, ModelRequest, Usage
from mproc.providers.base import BaseProvider, Pricing, RawResult

__all__ = ["OpenAICompatProvider", "OllamaProvider"]


class OpenAICompatProvider(BaseProvider):
    """Args:
        base_url: `/chat/completions` 앞까지. 예) `http://localhost:8000/v1`
        model: 서버가 부르는 모델 이름.
        api_key: 대부분 필요 없다. vLLM에 키를 걸어 뒀다면 준다.
        timeout_s: 자체 호스팅은 첫 요청에서 모델 로딩 때문에 오래 걸릴 수 있다.
        gpu_usd_per_hour: 주면 `지연 × 시간당 단가`로 비용을 환산한다.
        client: `post`를 가진 무엇이든. 테스트에서 스텁을 꽂는 자리.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str | None = None,
        timeout_s: float = 300.0,
        gpu_usd_per_hour: float | None = None,
        pricing: Pricing | None = None,
        client: Any = None,
        extra_body: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.id = id or f"selfhosted.openai_compat:{model}"
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.gpu_usd_per_hour = gpu_usd_per_hour
        self.extra_body = dict(extra_body or {})
        # 자체 호스팅의 토큰 단가는 0이지만 "모른다"는 아니다.
        self.pricing = pricing or Pricing(0.0, 0.0)
        self._client = client
        self._owns_client = client is None

    # ------------------------------------------------------------------ 준비

    def _http(self) -> Any:
        if self._client is None:
            try:
                import httpx
            except ImportError as e:  # pragma: no cover - 설치 안내
                raise ImportError(
                    "httpx가 없다. pip install 'mproc-providers[selfhosted]'"
                ) from e
            headers = {"Content-Type": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            self._client = httpx.AsyncClient(
                base_url=self.base_url, timeout=self.timeout_s, headers=headers
            )
        return self._client

    def key_fingerprint(self) -> str:
        return (self.api_key[:7] + "...") if self.api_key else "none"

    # ------------------------------------------------------------------ 호출

    @staticmethod
    def _content(req: ModelRequest) -> Any:
        """이미지가 없으면 그냥 문자열. 있으면 OpenAI 비전 형식의 블록 배열."""
        if not req.media:
            return req.prompt
        blocks: list[dict[str, Any]] = [
            {"type": "image_url", "image_url": {"url": _data_uri(m)}} for m in req.media
        ]
        blocks.append({"type": "text", "text": req.prompt})
        return blocks

    def _body(self, req: ModelRequest) -> dict[str, Any]:
        p: GenParams = req.params
        messages: list[dict[str, Any]] = []
        if req.system:
            messages.append({"role": "system", "content": req.system})
        messages.append({"role": "user", "content": self._content(req)})

        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": p.max_tokens,
            "temperature": p.temperature,
        }
        if p.top_p is not None:
            body["top_p"] = p.top_p
        if p.stop:
            body["stop"] = list(p.stop)
        if p.seed is not None:
            # 자체 호스팅은 seed를 받는다 — 클라우드와 다른 점이고, 재현성의 근거가 된다.
            body["seed"] = p.seed
        body.update(self.extra_body)
        body.update(p.extra)
        return body

    async def _call(self, req: ModelRequest) -> RawResult:
        response = await self._http().post("/chat/completions", json=self._body(req))
        _raise_for_status(response)
        data = response.json()

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = message.get("content") or ""
        usage_raw = data.get("usage") or {}
        usage = Usage(
            input_tokens=usage_raw.get("prompt_tokens", 0) or 0,
            output_tokens=usage_raw.get("completion_tokens", 0) or 0,
        )
        return RawResult(
            text=text,
            raw=data,
            usage=usage,
            finish_reason=choice.get("finish_reason"),
            meta={"endpoint": self.base_url},
        )

    async def generate(self, req: ModelRequest):
        resp = await super().generate(req)
        if self.gpu_usd_per_hour:
            # GPU-초 환산. 토큰이 공짜여도 GPU 시간은 공짜가 아니다.
            resp.cost_usd = resp.latency_ms / 1000 / 3600 * self.gpu_usd_per_hour
            resp.provider_meta["cost_basis"] = "gpu_time"
        return resp

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            close = getattr(self._client, "aclose", None)
            if close is not None:
                await close()


class OllamaProvider(OpenAICompatProvider):
    """Ollama. 기본 포트만 다르고 나머지는 같다."""

    def __init__(self, model: str, *, base_url: str = "http://localhost:11434/v1", **kw: Any):
        kw.setdefault("id", f"selfhosted.ollama:{model}")
        super().__init__(base_url, model, **kw)


def _data_uri(m: MediaPayload) -> str:
    if m.url and m.data is None:
        return m.url
    encoded = base64.standard_b64encode(m.data or b"").decode("ascii")
    return f"data:{m.mime};base64,{encoded}"


def _raise_for_status(response: Any) -> None:
    """HTTP 오류를 상태 코드를 단 예외로 바꾼다. 번역은 base가 한다."""
    status = getattr(response, "status_code", 200)
    if status < 400:
        return
    body = ""
    try:
        body = response.text[:500]
    except (AttributeError, UnicodeDecodeError):  # pragma: no cover
        pass
    error = RuntimeError(f"HTTP {status}: {body}")
    error.status_code = status  # type: ignore[attr-defined]
    raise error
