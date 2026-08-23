"""프롬프트 렌더링 — 템플릿 + 케이스 변수 → 최종 문자열.

프롬프트를 코드 안에 문자열로 박아두면 두 가지가 불가능해진다.

1. **버전 비교** — v2와 v3 중 뭐가 나은지 나란히 실험할 수 없다
2. **원인 추적** — 3주 전 실행이 왜 좋았는지 알려면 그때 쓴 프롬프트가 남아 있어야 한다

그래서 프롬프트에는 버전 태그가 붙고, 그 태그는 결과 기록에 그대로 저장된다.

**변수가 비면 시끄럽게 실패한다.** Jinja2의 기본값은 없는 변수를 빈 문자열로 만드는 것인데,
그러면 "참고: " 뒤가 텅 빈 프롬프트가 조용히 모델에게 간다. `StrictUndefined`로 막는다.
"""

from __future__ import annotations

import os
from pathlib import Path

from mproc.core import TestCase, sha256_text

__all__ = ["PromptTemplate"]


class PromptTemplate:
    """`core.PromptRenderer` 프로토콜 구현.

    ```python
    tpl = PromptTemplate.from_file("prompts/receipt/v3.jinja")
    system, prompt = tpl.render(case)
    ```

    Args:
        template: 템플릿 문자열.
        version: 버전 태그. 파일에서 읽으면 경로에서 딴다 (`prompts/receipt/v3.jinja`
            → `receipt/v3`). 결과 기록과 캐시 열쇠에 그대로 들어간다.
        system: 시스템 프롬프트. 이것도 템플릿이라 케이스 변수를 쓸 수 있다.
        extra: 모든 케이스에 공통으로 넣을 변수 (예: 서비스 이름).

    케이스에서 꺼내 쓸 수 있는 변수:
        `case.inputs`의 키들 + `case_id` · `expected` · `tags` · `media_count`
    """

    def __init__(
        self,
        template: str,
        *,
        version: str | None = None,
        system: str | None = None,
        extra: dict[str, object] | None = None,
    ) -> None:
        self.source = template
        self.system_source = system
        self.extra = dict(extra or {})
        # 버전을 안 주면 내용 지문으로 대신한다. 없는 것보다 낫다 —
        # 적어도 "그때와 지금이 같은 프롬프트인가"는 답할 수 있다.
        self.version = version or "sha256:" + sha256_text(template)[:12]

        env = _environment()
        self._template = env.from_string(template)
        self._system = env.from_string(system) if system is not None else None

    @classmethod
    def from_file(
        cls,
        path: str | os.PathLike[str],
        *,
        version: str | None = None,
        system_path: str | os.PathLike[str] | None = None,
        extra: dict[str, object] | None = None,
    ) -> PromptTemplate:
        p = Path(path)
        system = Path(system_path).read_text(encoding="utf-8") if system_path else None
        return cls(
            p.read_text(encoding="utf-8"),
            version=version or _version_from_path(p),
            system=system,
            extra=extra,
        )

    def variables(self, case: TestCase) -> dict[str, object]:
        return {
            **self.extra,
            **case.inputs,
            "case_id": case.id,
            "expected": case.expected,
            "tags": case.tags,
            "media_count": len(case.media),
        }

    def render(self, case: TestCase) -> tuple[str | None, str]:
        """(system, prompt)를 돌려준다. 순서에 주의 — system이 먼저다."""
        variables = self.variables(case)
        try:
            prompt = self._template.render(**variables)
            system = self._system.render(**variables) if self._system else None
        except Exception as e:  # noqa: BLE001 - jinja2 예외를 그대로 올리면 원인이 안 보인다
            raise ValueError(
                f"프롬프트 렌더링 실패 (케이스 {case.id}, 버전 {self.version}): {e}"
            ) from e
        return system, prompt.strip()


def _version_from_path(path: Path) -> str:
    """`prompts/receipt/v3.jinja` → `receipt/v3`."""
    parts = list(path.with_suffix("").parts)
    if "prompts" in parts:
        parts = parts[parts.index("prompts") + 1 :]
    return "/".join(parts[-2:]) if len(parts) >= 2 else (parts[-1] if parts else "unknown")


def _environment():
    try:
        from jinja2 import Environment, StrictUndefined
    except ImportError as e:  # pragma: no cover - 설치 안내
        raise ImportError(
            "jinja2가 없다. pip install mproc-toolkit (jinja2는 기본 의존이다)"
        ) from e

    return Environment(
        undefined=StrictUndefined,  # 변수가 비면 조용히 넘어가지 않고 실패한다
        keep_trailing_newline=False,
        autoescape=False,  # 프롬프트는 HTML이 아니다. 이스케이프하면 오히려 망가진다
    )
