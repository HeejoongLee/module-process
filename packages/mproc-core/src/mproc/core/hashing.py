"""해시 규칙 — 캐시 열쇠와 설정 지문.

**D2 결정 사항.** `cache_key()`의 입력 목록을 바꾸면 기존 캐시가 전부 무효가 되므로,
`core`의 append-only 규칙이 여기에도 적용된다. 변경이 필요하면 `cache_key_v2`를 추가한다.

열쇠에 들어가는 것 = **결과에 영향을 주는 모든 것**:
    프로바이더 · 모델 · 파라미터 · system · 최종 프롬프트 · 이미지 지문 · 프롬프트 버전

열쇠에 **들어가지 않는 것**과 그 이유:

- `attempt` (재시도 회차) — 넣으면 재시도마다 열쇠가 달라져 캐시가 사실상 동작하지 않는다.
  재시도는 "같은 질문을 다시 하는 것"이므로 같은 열쇠를 써야 한다.
  캐시를 일부러 우회하고 싶으면 `attempt`가 아니라 `cache_mode`(off/refresh)로 한다.
- `case_id` — 같은 프롬프트라면 어느 케이스에서 왔든 답은 같다.
- 기본값 그대로인 파라미터 — `exclude_defaults=True`로 뺀다.
  신규 파라미터가 기본값을 갖고 추가되어도 **기존 열쇠가 그대로 유지된다.**
  이것이 append-only 규칙과 캐시 호환성을 동시에 지키는 방법이다.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from mproc.core.types import GenParams

__all__ = ["cache_key", "config_hash", "sha256_bytes", "sha256_text", "CACHE_KEY_VERSION"]

CACHE_KEY_VERSION = "ck1"
"""열쇠 형식 버전. 규칙이 바뀌면 이 값을 올리는 대신 cache_key_v2를 새로 만든다."""


def sha256_bytes(data: bytes) -> str:
    """바이트의 지문. 미디어 캐시 열쇠의 재료."""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def _canonical(obj: Any) -> str:
    """같은 내용이면 같은 문자열이 나오도록 직렬화한다."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def cache_key(
    provider_id: str,
    model: str,
    params: GenParams,
    system: str | None,
    prompt: str,
    media_sha: list[str],
    prompt_version: str | None = None,
) -> str:
    """모델 호출 하나를 식별하는 열쇠.

    같은 열쇠 = 같은 질문 = 저장된 답을 재사용해도 되는 상황.

    Args:
        media_sha: 이미지 지문들. **순서를 유지한다** — 순서가 바뀌면 다른 질문이다.
    """
    payload = {
        "v": CACHE_KEY_VERSION,
        "provider": provider_id,
        "model": model,
        "params": params.model_dump(mode="json", exclude_defaults=True),
        "system": system,
        "prompt": prompt,
        "media": list(media_sha),
        "prompt_version": prompt_version,
    }
    return sha256_text(_canonical(payload))


def config_hash(config: dict[str, Any]) -> str:
    """병합 완료된 설정 전체의 지문. manifest에 남겨 재현의 근거로 쓴다."""
    return sha256_text(_canonical(config))
