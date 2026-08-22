"""LLM 출력에서 JSON을 안전하게 꺼낸다.

"JSON만 출력하세요"라고 써도 모델은 인사말을 붙이고, 코드블록으로 감싸고,
마지막 쉼표를 남기고, 홑따옴표를 쓴다. 이걸 매번 손으로 처리하면 코드가 지저분해지고,
무엇보다 **얼마나 자주 실패하는지 세지 못한다.**

실패도 값으로 돌아온다. `ParsedOutput(ok=False, error=...)`가 곧 `parse_failure_rate`의 재료다.
"""

from __future__ import annotations

import ast
import json
import re
from typing import Any

from mproc.core import ModelResponse, ParsedOutput

__all__ = ["JsonParser", "extract_code_blocks", "extract_json_candidates"]

_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*\r?\n(.*?)(?:```|\Z)", re.DOTALL)
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")
_INVISIBLE = "\ufeff\u200b\u200c\u200d\u2060"
_OPENERS = {"{": "}", "[": "]"}


def extract_code_blocks(text: str, lang: str | None = None) -> list[str]:
    """```로 감싼 블록의 내용만 뽑는다.

    Args:
        lang: 지정하면 그 언어 태그가 붙은 블록만. 대소문자는 무시한다.

    닫는 ```가 없어도(응답이 잘렸을 때) 열린 블록의 내용을 돌려준다 —
    잘린 응답에서 앞부분만이라도 건지는 편이 낫다.
    """
    out = []
    for tag, body in _FENCE.findall(text):
        if lang is None or tag.lower() == lang.lower():
            out.append(body.strip())
    return out


def _balanced_spans(text: str) -> list[str]:
    """문자열/이스케이프를 존중하며 균형 잡힌 {...} · [...]를 찾는다."""
    spans: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch not in _OPENERS:
            i += 1
            continue
        stack = [_OPENERS[ch]]
        j = i + 1
        in_str = False
        quote = ""
        while j < n and stack:
            c = text[j]
            if in_str:
                if c == "\\":
                    j += 2
                    continue
                if c == quote:
                    in_str = False
            elif c in "\"'":
                in_str, quote = True, c
            elif c in _OPENERS:
                stack.append(_OPENERS[c])
            elif c in "}]":
                if c == stack[-1]:
                    stack.pop()
                else:  # 짝이 안 맞는다 — 이 시작점은 버린다
                    break
            j += 1
        if not stack:
            spans.append(text[i:j])
            i = j
        else:
            i += 1
    return spans


def extract_json_candidates(text: str) -> list[str]:
    """JSON일 가능성이 있는 조각들을 그럴듯한 순서로 돌려준다.

    순서가 중요하다. ```json 블록이 있으면 그게 모델의 의도다.
    """
    text = text.strip().strip(_INVISIBLE)
    candidates: list[str] = []

    def add(c: str) -> None:
        c = c.strip().strip(_INVISIBLE)
        if c and c not in candidates:
            candidates.append(c)

    for block in extract_code_blocks(text, lang="json"):
        add(block)
    for block in extract_code_blocks(text):
        add(block)
    add(text)
    for span in _balanced_spans(text):
        add(span)
    return candidates


def _loads(raw: str, repair: bool) -> tuple[bool, Any, str]:
    try:
        return True, json.loads(raw), ""
    except (json.JSONDecodeError, ValueError) as e:
        first_error = str(e)
    if not repair:
        return False, None, first_error

    # 마지막 쉼표: {"a": 1,} → {"a": 1}
    patched = _TRAILING_COMMA.sub(r"\1", raw)
    if patched != raw:
        try:
            return True, json.loads(patched), ""
        except (json.JSONDecodeError, ValueError):
            pass

    # 홑따옴표 · True/False/None 같은 파이썬 리터럴.
    # ast.literal_eval은 코드를 실행하지 않는다 — eval을 쓰면 안 되는 이유가 그것이다.
    try:
        value = ast.literal_eval(patched)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return False, None, first_error
    if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
        return True, value, ""
    return False, None, first_error


class JsonParser:
    """`core.Parser` 프로토콜 구현.

    ```python
    parsed = JsonParser(schema=MySchema).parse_text(llm_output)
    if not parsed.ok:
        log.warning("파싱 실패: %s", parsed.error)
    ```

    Args:
        schema: pydantic 모델 클래스. 주면 검증까지 하고, 값은 **dict로 정규화**해서 담는다
            (모델 인스턴스를 그대로 두면 JSONL로 저장할 때 걸린다).
        strict: True면 추출을 시도하지 않는다. 응답 전체가 JSON이어야 한다.
            "JSON만 출력" 지시를 모델이 지키는지 자체를 측정하고 싶을 때 쓴다.
        repair: 마지막 쉼표·홑따옴표 같은 흔한 오류를 고쳐서 다시 시도한다.
        key: 주면 파싱 결과에서 이 키만 꺼낸다.
    """

    name = "json"

    def __init__(
        self,
        schema: Any = None,
        *,
        strict: bool = False,
        repair: bool = True,
        key: str | None = None,
    ) -> None:
        self.schema = schema
        self.strict = strict
        self.repair = repair
        self.key = key

    def parse_text(self, text: str) -> ParsedOutput:
        if not text or not text.strip():
            return ParsedOutput(ok=False, error="빈 응답")

        candidates = [text.strip()] if self.strict else extract_json_candidates(text)
        last_error = "JSON을 찾지 못했다"
        for raw in candidates:
            ok, value, err = _loads(raw, self.repair)
            if not ok:
                last_error = err or last_error
                continue
            if self.key is not None:
                if not isinstance(value, dict) or self.key not in value:
                    last_error = f"키 '{self.key}'가 없다"
                    continue
                value = value[self.key]
            return self._validate(value)
        return ParsedOutput(ok=False, error=last_error)

    def parse(self, resp: ModelResponse) -> ParsedOutput:
        if resp.error:
            return ParsedOutput(ok=False, error=f"호출 실패로 파싱 불가: {resp.error}")
        return self.parse_text(resp.text)

    def _validate(self, value: Any) -> ParsedOutput:
        if self.schema is None:
            return ParsedOutput(ok=True, value=value)
        try:
            model = self.schema.model_validate(value)
        except AttributeError:  # pydantic 모델이 아니면 호출 가능한 검증자로 본다
            try:
                return ParsedOutput(ok=True, value=self.schema(value))
            except Exception as e:  # noqa: BLE001 - 사용자 검증자의 어떤 실패든 값으로 만든다
                return ParsedOutput(ok=False, error=f"검증 실패: {e}")
        except Exception as e:  # noqa: BLE001 - pydantic ValidationError 등
            return ParsedOutput(ok=False, error=f"스키마 불일치: {e}")
        return ParsedOutput(ok=True, value=model.model_dump(mode="json"))
