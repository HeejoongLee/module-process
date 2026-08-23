"""정규식으로 값 하나 꺼내기.

모델이 JSON을 못 뱉는 과제가 있다. "총액은 12,500원입니다" 같은 문장에서
숫자만 필요할 때 JSON을 강요하는 것보다 정규식이 낫다.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from mproc.core import ModelResponse, ParsedOutput

__all__ = ["RegexParser"]


class RegexParser:
    """core.Parser 프로토콜 구현.

    Args:
        pattern: 찾을 정규식. 그룹이 있으면 그 그룹을, 없으면 전체 일치를 값으로 쓴다.
        group: 쓸 그룹 번호나 이름.
        find_all: True면 모든 일치를 목록으로 돌려준다.
        cast: int/float 같은 변환. 설정 파일에서는 이름으로 적는다. 실패하면 파싱 실패다.
        flags: re.IGNORECASE 등.
    """

    name = "regex"

    def __init__(
        self,
        pattern: str,
        *,
        group: int | str = 1,
        find_all: bool = False,
        cast: Callable[[str], Any] | str | None = None,
        flags: int = 0,
    ) -> None:
        self.pattern = re.compile(pattern, flags)
        self.group = group
        self.find_all = find_all
        self.cast = _resolve_cast(cast)

    def parse_text(self, text: str) -> ParsedOutput:
        if not text:
            return ParsedOutput(ok=False, error="빈 응답")

        if self.find_all:
            found = [self._pick(m) for m in self.pattern.finditer(text)]
            if not found:
                return ParsedOutput(ok=False, error=f"일치 없음: {self.pattern.pattern}")
            return self._cast_many(found)

        match = self.pattern.search(text)
        if match is None:
            return ParsedOutput(ok=False, error=f"일치 없음: {self.pattern.pattern}")
        return self._cast_many([self._pick(match)], single=True)

    def parse(self, resp: ModelResponse) -> ParsedOutput:
        if resp.error:
            return ParsedOutput(ok=False, error=f"호출 실패로 파싱 불가: {resp.error}")
        return self.parse_text(resp.text)

    def _pick(self, match: re.Match[str]) -> str:
        if not match.groups() and self.group == 1:
            return match.group(0)
        return match.group(self.group)

    def _cast_many(self, raws: list[str], *, single: bool = False) -> ParsedOutput:
        if self.cast is not None:
            try:
                values: list[Any] = [self.cast(r) for r in raws]
            except (ValueError, TypeError) as e:
                return ParsedOutput(ok=False, error=f"변환 실패: {e}")
        else:
            values = list(raws)
        return ParsedOutput(ok=True, value=values[0] if single else values)


def _resolve_cast(cast: Any) -> Any:
    """설정 파일에서 cast: int 처럼 이름으로 적을 수 있게."""
    if cast is None or callable(cast):
        return cast
    known = {"int": _clean_int, "float": _clean_float, "str": str}
    if cast in known:
        return known[cast]
    raise ValueError(f"모르는 변환: {cast} (지원: int, float, str)")


def _clean_int(raw: str) -> int:
    return int(_clean(raw))


def _clean_float(raw: str) -> float:
    return float(_clean(raw))


def _clean(raw: str) -> str:
    """12,500 원 → 12500. 모델은 쉼표와 공백을 섞어 쓴다."""
    return raw.strip().replace(",", "").replace(" ", "")
