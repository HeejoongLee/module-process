"""응답에서 코드 블록 꺼내기.

코드 생성 과제에서 모델은 설명과 코드를 섞어 답한다.
실행하거나 채점할 것은 코드뿐이다.
"""

from __future__ import annotations

from mproc.core import ModelResponse, ParsedOutput
from mproc.parsers.json_parser import extract_code_blocks

__all__ = ["CodeParser"]


class CodeParser:
    """core.Parser 프로토콜 구현.

    Args:
        lang: 언어 태그로 거른다. 생략하면 아무 블록이나.
        index: 여러 블록 중 몇 번째. 기본은 첫 번째.
        join: True면 모든 블록을 빈 줄로 이어 붙인다.
        fallback_to_text: 코드 블록이 하나도 없으면 응답 전체를 코드로 본다.
            "코드만 답하세요"라고 시킨 경우에 맞다.
    """

    name = "code"

    def __init__(
        self,
        lang: str | None = None,
        *,
        index: int = 0,
        join: bool = False,
        fallback_to_text: bool = False,
    ) -> None:
        self.lang = lang
        self.index = index
        self.join = join
        self.fallback_to_text = fallback_to_text

    def parse_text(self, text: str) -> ParsedOutput:
        if not text or not text.strip():
            return ParsedOutput(ok=False, error="빈 응답")

        blocks = extract_code_blocks(text, lang=self.lang)
        if not blocks:
            if self.fallback_to_text:
                return ParsedOutput(ok=True, value=text.strip())
            wanted = f"({self.lang}) " if self.lang else ""
            return ParsedOutput(ok=False, error=f"코드 블록 {wanted}없음")

        if self.join:
            return ParsedOutput(ok=True, value="\n\n".join(blocks))
        if self.index >= len(blocks):
            return ParsedOutput(
                ok=False, error=f"블록이 {len(blocks)}개뿐인데 {self.index}번째를 요구했다"
            )
        return ParsedOutput(ok=True, value=blocks[self.index])

    def parse(self, resp: ModelResponse) -> ParsedOutput:
        if resp.error:
            return ParsedOutput(ok=False, error=f"호출 실패로 파싱 불가: {resp.error}")
        return self.parse_text(resp.text)
