"""텍스트 채점자 — 정답이 문장일 때.

`expected == actual`이 통하지 않는 경우가 있다. 요약, 번역, 설명처럼
**같은 뜻인데 글자가 다른** 답이다.

여기 있는 것은 전부 비용 0이다. 임베딩 유사도(`[semantic]` extra)와
LLM 심사는 M6에서 붙는다 — 둘 다 돈이 든다.
"""

from __future__ import annotations

import re
from typing import Any

from mproc.core import ModelResponse, ParsedOutput, ScoreResult, TestCase

__all__ = ["EditSimilarity", "RougeL", "TokenF1", "edit_distance", "lcs_length"]

_TOKEN = re.compile(r"\w+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def edit_distance(a: str, b: str) -> int:
    """레벤슈타인 거리. 한 줄씩만 들고 있어 메모리가 O(min(n,m))이다."""
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)

    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        for j, cb in enumerate(b, start=1):
            current.append(
                min(
                    previous[j] + 1,  # 삭제
                    current[j - 1] + 1,  # 삽입
                    previous[j - 1] + (ca != cb),  # 치환
                )
            )
        previous = current
    return previous[-1]


def lcs_length(a: list[str], b: list[str]) -> int:
    """최장 공통 부분수열 길이. ROUGE-L의 재료다."""
    if not a or not b:
        return 0
    previous = [0] * (len(b) + 1)
    for token_a in a:
        current = [0]
        for j, token_b in enumerate(b, start=1):
            if token_a == token_b:
                current.append(previous[j - 1] + 1)
            else:
                current.append(max(previous[j], current[j - 1]))
        previous = current
    return previous[-1]


def _text_of(parsed: ParsedOutput | None, resp: ModelResponse, use_parsed: bool) -> str:
    if use_parsed and parsed is not None and parsed.ok:
        return parsed.value if isinstance(parsed.value, str) else str(parsed.value)
    return resp.text


class EditSimilarity:
    """글자 단위 유사도. `1 - 거리/최대길이`.

    OCR처럼 **한두 글자 차이**가 의미 있는 과제에 쓴다.
    """

    requires_reference = True

    def __init__(self, name: str = "edit_similarity", *, threshold: float = 0.9,
                 use_parsed: bool = False) -> None:
        self.name = name
        self.threshold = threshold
        self.use_parsed = use_parsed

    async def score(self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse) -> ScoreResult:
        expected, actual = str(case.expected), _text_of(parsed, resp, self.use_parsed)
        longest = max(len(expected), len(actual))
        similarity = 1.0 if longest == 0 else 1 - edit_distance(expected, actual) / longest
        return ScoreResult(
            scorer=self.name,
            score=round(similarity, 4),
            passed=similarity >= self.threshold,
            detail={"distance": edit_distance(expected, actual), "length": longest},
        )


class RougeL:
    """최장 공통 부분수열 기반 F1. 요약 채점의 기본기다.

    **순서를 본다.** 같은 단어를 뒤죽박죽 섞어 놓으면 점수가 떨어진다 —
    단어 집합만 보는 지표는 그걸 놓친다.
    """

    requires_reference = True

    def __init__(self, name: str = "rouge_l", *, threshold: float = 0.5,
                 use_parsed: bool = False) -> None:
        self.name = name
        self.threshold = threshold
        self.use_parsed = use_parsed

    async def score(self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse) -> ScoreResult:
        reference = tokenize(str(case.expected))
        candidate = tokenize(_text_of(parsed, resp, self.use_parsed))
        common = lcs_length(reference, candidate)

        precision = common / len(candidate) if candidate else 0.0
        recall = common / len(reference) if reference else 0.0
        f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)

        return ScoreResult(
            scorer=self.name,
            score=round(f1, 4),
            passed=f1 >= self.threshold,
            detail={
                "precision": round(precision, 4),
                "recall": round(recall, 4),
                "lcs": common,
            },
        )


class TokenF1:
    """단어 겹침 F1. 순서를 보지 않는다 — 짧은 답이나 키워드 추출에 맞다."""

    requires_reference = True

    def __init__(self, name: str = "token_f1", *, threshold: float = 0.5,
                 use_parsed: bool = False) -> None:
        self.name = name
        self.threshold = threshold
        self.use_parsed = use_parsed

    async def score(self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse) -> ScoreResult:
        reference = tokenize(str(case.expected))
        candidate = tokenize(_text_of(parsed, resp, self.use_parsed))
        if not reference or not candidate:
            return ScoreResult(scorer=self.name, score=0.0, passed=False,
                               detail={"reason": "빈 텍스트"})

        overlap = _multiset_overlap(reference, candidate)
        precision = overlap / len(candidate)
        recall = overlap / len(reference)
        f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
        return ScoreResult(
            scorer=self.name,
            score=round(f1, 4),
            passed=f1 >= self.threshold,
            detail={"precision": round(precision, 4), "recall": round(recall, 4)},
        )


def _multiset_overlap(a: list[str], b: list[str]) -> int:
    """중복을 세는 겹침. 같은 단어를 열 번 반복해서 점수를 올리지 못하게 한다."""
    from collections import Counter

    counts_a, counts_b = Counter(a), Counter(b)
    return sum(min(counts_a[token], counts_b[token]) for token in counts_a.keys() & counts_b.keys())


def _as_text(value: Any) -> str:  # pragma: no cover - 편의 함수
    return value if isinstance(value, str) else str(value)
