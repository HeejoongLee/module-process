"""규칙 채점자 — 비용 0.

"채점"이라는 말이 거창하게 들리지만 실제로는 `expected == actual` 비교가 8할이다.
LLM 심사는 "요약 품질"처럼 **정답을 미리 적을 수 없을 때의 최후 수단**이다(M6).

모든 채점자는 `core.Scorer` 프로토콜을 만족한다:
`async score(case, parsed, resp) -> ScoreResult`

I/O가 없는데 `async`인 이유는 LLM 심사와 같은 자리에 꽂히기 위해서다.
호출부가 채점자 종류를 몰라도 되게 하는 값이 그 비용보다 크다.
"""

from __future__ import annotations

import re
from typing import Any

from mproc.core import ModelResponse, ParsedOutput, ScoreResult, TestCase

__all__ = ["ExactMatch", "FieldExact", "Contains", "RegexMatch", "LatencyBudget", "ParseOk"]


def _failed(name: str, parsed: ParsedOutput | None, detail: dict[str, Any] | None = None):
    """파싱이 실패했으면 채점할 것이 없다. 0점으로 남긴다 — 분모에서 빼지 않는다."""
    return ScoreResult(
        scorer=name,
        score=0.0,
        passed=False,
        detail={
            "reason": "파싱 실패",
            "error": (parsed.error if parsed else None),
            **(detail or {}),
        },
    )


class ExactMatch:
    """정답과 완전히 같은가. 정규화 옵션이 붙어 있다.

    `2026-08-19`와 `2026/08/19`는 둘 다 맞지만 문자열 비교는 실패한다.
    그런 경우를 위해 `normalize`를 준다.
    """

    requires_reference = True

    def __init__(
        self,
        name: str = "exact_match",
        *,
        strip: bool = True,
        casefold: bool = False,
        use_text: bool = False,
    ) -> None:
        self.name = name
        self.strip = strip
        self.casefold = casefold
        self.use_text = use_text  # 파싱 결과 대신 응답 원문과 비교

    def normalize(self, value: Any) -> Any:
        if isinstance(value, str):
            if self.strip:
                value = value.strip()
            if self.casefold:
                value = value.casefold()
        return value

    async def score(
        self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse
    ) -> ScoreResult:
        if self.use_text:
            actual = resp.text
        elif parsed is None or not parsed.ok:
            return _failed(self.name, parsed)
        else:
            actual = parsed.value

        a, b = self.normalize(actual), self.normalize(case.expected)
        hit = a == b
        return ScoreResult(
            scorer=self.name,
            score=1.0 if hit else 0.0,
            passed=hit,
            detail={} if hit else {"expected": b, "actual": a},
        )


class FieldExact:
    """딕셔너리를 필드별로 채점한다. 4개 중 3개면 0.75점.

    전부 아니면 0점으로 처리하면 "총액만 틀렸다"와 "전부 틀렸다"를 구분할 수 없다.
    어디가 틀렸는지가 `detail`에 남는다 — 원인 추적의 시작점이다.
    """

    requires_reference = True

    def __init__(
        self,
        fields: list[str] | None = None,
        name: str = "field_exact",
        *,
        threshold: float = 1.0,
    ) -> None:
        self.name = name
        self.fields = fields
        self.threshold = threshold

    async def score(
        self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse
    ) -> ScoreResult:
        if parsed is None or not parsed.ok:
            return _failed(self.name, parsed)
        expected = case.expected
        actual = parsed.value
        if not isinstance(expected, dict) or not isinstance(actual, dict):
            return ScoreResult(
                scorer=self.name,
                score=0.0,
                passed=False,
                detail={"reason": "딕셔너리가 아니다"},
            )

        fields = self.fields or list(expected.keys())
        if not fields:
            return ScoreResult(scorer=self.name, score=0.0, passed=False,
                               detail={"reason": "비교할 필드가 없다"})

        per_field = {f: expected.get(f) == actual.get(f) for f in fields}
        score = sum(per_field.values()) / len(fields)
        return ScoreResult(
            scorer=self.name,
            score=score,
            passed=score >= self.threshold,
            detail={
                **per_field,
                "wrong": {
                    f: {"expected": expected.get(f), "actual": actual.get(f)}
                    for f, ok in per_field.items()
                    if not ok
                },
            },
        )


class Contains:
    """정답 문자열이 응답에 들어 있는가. 서술형 답의 최소 검사."""

    requires_reference = True

    def __init__(self, name: str = "contains", *, casefold: bool = True) -> None:
        self.name = name
        self.casefold = casefold

    async def score(
        self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse
    ) -> ScoreResult:
        needle, hay = str(case.expected), resp.text
        if self.casefold:
            needle, hay = needle.casefold(), hay.casefold()
        hit = needle in hay
        return ScoreResult(
            scorer=self.name, score=1.0 if hit else 0.0, passed=hit,
            detail={} if hit else {"expected_substring": str(case.expected)},
        )


class RegexMatch:
    """응답이 정규식에 맞는가. 형식 검사에 쓴다."""

    requires_reference = False

    def __init__(self, pattern: str, name: str = "regex", *, flags: int = 0) -> None:
        self.name = name
        self.pattern = re.compile(pattern, flags)

    async def score(
        self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse
    ) -> ScoreResult:
        hit = bool(self.pattern.search(resp.text))
        return ScoreResult(
            scorer=self.name, score=1.0 if hit else 0.0, passed=hit,
            detail={"pattern": self.pattern.pattern},
        )


class LatencyBudget:
    """제한 시간 안에 왔는가. **정확해도 느리면 제품에서는 실패다.**"""

    requires_reference = False

    def __init__(self, limit_ms: int, name: str = "latency_budget") -> None:
        self.name = name
        self.limit_ms = limit_ms

    async def score(
        self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse
    ) -> ScoreResult:
        ok = resp.latency_ms <= self.limit_ms
        return ScoreResult(
            scorer=self.name,
            score=1.0 if ok else 0.0,
            passed=ok,
            detail={"limit_ms": self.limit_ms, "actual_ms": resp.latency_ms},
        )


class ParseOk:
    """파싱에 성공했는가. 이 비율이 `parse_failure_rate`가 되고 게이트 항목이 된다.

    2%를 넘으면 모델이 지시를 안 따르고 있다는 신호이고, 프롬프트를 고쳐야 한다는 뜻이다.
    """

    name = "parse_ok"
    requires_reference = False

    async def score(
        self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse
    ) -> ScoreResult:
        ok = bool(parsed and parsed.ok)
        return ScoreResult(
            scorer=self.name,
            score=1.0 if ok else 0.0,
            passed=ok,
            detail={} if ok else {"error": parsed.error if parsed else "파서 없음"},
        )
