"""우리 서비스 API — 모델이 아니라 **제품 전체**를 시험한다.

우리 서비스에는 모델 앞뒤로 전처리·후처리·필터가 붙어 있다.
모델만 테스트하면 그 부분의 버그를 못 잡는다. 이 어댑터는 그걸 통째로 블랙박스로 본다.

서비스마다 요청·응답 모양이 다르므로 **매핑을 설정으로 받는다.**

    provider:
      type: service.http_endpoint
      base_url: ${SERVICE_URL}
      path: /v1/receipts:extract
      body:
        image: "{media_data_uri}"
        instruction: "{prompt}"
      text_path: result.text
      headers:
        Authorization: "Bearer ${SERVICE_TOKEN}"

토큰 수를 서비스가 알려주지 않으면 `usage`는 0으로 남는다. 그건 정직한 0이다 —
모르는 것을 지어내지 않는다.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from mproc.core import ModelRequest, Usage
from mproc.providers.base import BaseProvider, Pricing, RawResult

__all__ = ["HttpEndpointProvider"]


class HttpEndpointProvider(BaseProvider):
    """Args:
        base_url: 서비스 주소.
        path: 호출할 경로.
        body: 요청 본문 틀. 문자열 값 안의 `{prompt}` · `{system}` · `{case_id}` ·
            `{media_data_uri}` · `{media_url}`가 치환된다.
            생략하면 `{"prompt": ...}`를 보낸다.
        text_path: 응답에서 답을 꺼낼 점 표기 경로 (`result.text`).
            생략하면 응답 전체를 JSON 문자열로 쓴다.
        usage_path: 토큰 수가 있는 경로. `{input_tokens, output_tokens}` 형태를 기대한다.
        headers: 인증 등. **키 원문은 설정 파일이 아니라 환경변수로 받는다.**
        method: 기본 POST.
    """

    def __init__(
        self,
        base_url: str,
        *,
        path: str = "/",
        body: dict[str, Any] | None = None,
        text_path: str | None = None,
        usage_path: str | None = None,
        headers: dict[str, str] | None = None,
        method: str = "POST",
        timeout_s: float = 60.0,
        pricing: Pricing | None = None,
        client: Any = None,
        id: str = "service.http_endpoint",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.path = path if path.startswith("/") else "/" + path
        self.body_template = body
        self.text_path = text_path
        self.usage_path = usage_path
        self.headers = dict(headers or {})
        self.method = method.upper()
        self.timeout_s = timeout_s
        self.id = id
        self.model = "service"
        self.pricing = pricing or Pricing(0.0, 0.0)
        self._client = client
        self._owns_client = client is None

    def _http(self) -> Any:
        if self._client is None:
            try:
                import httpx
            except ImportError as e:  # pragma: no cover - 설치 안내
                raise ImportError("httpx가 없다. pip install 'mproc-providers[service]'") from e
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout_s,
                headers={"Content-Type": "application/json", **self.headers},
            )
        return self._client

    def key_fingerprint(self) -> str:
        auth = self.headers.get("Authorization", "")
        return (auth[:14] + "...") if auth else "none"

    # ------------------------------------------------------------------ 매핑

    def _variables(self, req: ModelRequest) -> dict[str, str]:
        media = req.media[0] if req.media else None
        data_uri = ""
        if media is not None:
            if media.data is not None:
                encoded = base64.standard_b64encode(media.data).decode("ascii")
                data_uri = f"data:{media.mime};base64,{encoded}"
            elif media.url:
                data_uri = media.url
        return {
            "prompt": req.prompt,
            "system": req.system or "",
            "case_id": req.case_id or "",
            "media_data_uri": data_uri,
            "media_url": (media.url if media else "") or "",
        }

    def _fill(self, value: Any, variables: dict[str, str]) -> Any:
        if isinstance(value, str):
            # 전체가 하나의 자리표시자면 값을 그대로 넣는다(문자열 결합으로 망가뜨리지 않는다).
            stripped = value.strip()
            if stripped.startswith("{") and stripped.endswith("}"):
                key = stripped[1:-1]
                if key in variables:
                    return variables[key]
            for key, replacement in variables.items():
                value = value.replace("{" + key + "}", replacement)
            return value
        if isinstance(value, dict):
            return {k: self._fill(v, variables) for k, v in value.items()}
        if isinstance(value, list):
            return [self._fill(v, variables) for v in value]
        return value

    def _body(self, req: ModelRequest) -> dict[str, Any]:
        variables = self._variables(req)
        if self.body_template is None:
            body = {"prompt": req.prompt}
            if req.system:
                body["system"] = req.system
            if variables["media_data_uri"]:
                body["image"] = variables["media_data_uri"]
            return body
        return self._fill(self.body_template, variables)

    # ------------------------------------------------------------------ 호출

    async def _call(self, req: ModelRequest) -> RawResult:
        client = self._http()
        body = self._body(req)
        response = await client.request(self.method, self.path, json=body)
        _raise_for_status(response)

        try:
            data = response.json()
        except ValueError:
            # JSON이 아닌 서비스도 있다. 원문을 그대로 답으로 본다.
            return RawResult(text=response.text, raw={"text": response.text})

        text = _dig(data, self.text_path) if self.text_path else data
        if not isinstance(text, str):
            text = json.dumps(text, ensure_ascii=False)

        usage = Usage()
        if self.usage_path:
            raw_usage = _dig(data, self.usage_path) or {}
            if isinstance(raw_usage, dict):
                usage = Usage(
                    input_tokens=int(raw_usage.get("input_tokens", 0) or 0),
                    output_tokens=int(raw_usage.get("output_tokens", 0) or 0),
                )

        return RawResult(
            text=text,
            raw=data if isinstance(data, dict) else {"value": data},
            usage=usage,
            finish_reason=None,
            meta={"endpoint": self.base_url + self.path, "black_box": True},
        )

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            close = getattr(self._client, "aclose", None)
            if close is not None:
                await close()


def _dig(data: Any, path: str) -> Any:
    """`result.text` · `choices.0.message` 같은 점 표기 경로를 따라간다."""
    current = data
    for part in path.split("."):
        if isinstance(current, list):
            try:
                current = current[int(part)]
                continue
            except (ValueError, IndexError):
                return None
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _raise_for_status(response: Any) -> None:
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
