"""이미지 과제 전용 채점자 — 전부 비용 0.

VLM 평가에서 자주 쓰는 것들이다. 텍스트 채점자와 달리 **정답의 모양이 다르다** —
글자 인식은 문자열, 검출은 좌표, 세기는 숫자.
"""

from __future__ import annotations

from typing import Any

from mproc.core import ModelResponse, ParsedOutput, ScoreResult, TestCase
from mproc.scorers.text import edit_distance, tokenize

__all__ = ["CharErrorRate", "WordErrorRate", "BboxIoU", "CountingAccuracy"]


class CharErrorRate:
    """글자 인식 오류율(CER). **낮을수록 좋은 역방향 지표**라 점수는 뒤집어 담는다.

    `score = 1 - CER`로 저장하는 이유: 집계와 게이트가 "높을수록 좋다"를 가정한다.
    원래 값은 `detail.cer`에 그대로 남는다.
    """

    requires_reference = True

    def __init__(self, name: str = "cer", *, threshold: float = 0.05,
                 normalize_space: bool = True) -> None:
        self.name = name
        self.threshold = threshold  # CER 기준 (0.05 = 5% 이하면 통과)
        self.normalize_space = normalize_space

    def _prep(self, text: str) -> str:
        return " ".join(text.split()) if self.normalize_space else text

    async def score(self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse) -> ScoreResult:
        expected = self._prep(str(case.expected))
        actual = self._prep(resp.text)
        if not expected:
            return ScoreResult(scorer=self.name, score=0.0, passed=False,
                               detail={"reason": "정답이 비어 있다"})

        distance = edit_distance(expected, actual)
        cer = distance / len(expected)
        return ScoreResult(
            scorer=self.name,
            score=round(max(0.0, 1 - cer), 4),
            passed=cer <= self.threshold,
            detail={"cer": round(cer, 4), "errors": distance, "reference_len": len(expected)},
        )


class WordErrorRate:
    """단어 인식 오류율(WER). CER과 같은 방식이되 단위가 단어다."""

    requires_reference = True

    def __init__(self, name: str = "wer", *, threshold: float = 0.10) -> None:
        self.name = name
        self.threshold = threshold

    async def score(self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse) -> ScoreResult:
        reference = tokenize(str(case.expected))
        candidate = tokenize(resp.text)
        if not reference:
            return ScoreResult(scorer=self.name, score=0.0, passed=False,
                               detail={"reason": "정답이 비어 있다"})

        distance = _token_edit_distance(reference, candidate)
        wer = distance / len(reference)
        return ScoreResult(
            scorer=self.name,
            score=round(max(0.0, 1 - wer), 4),
            passed=wer <= self.threshold,
            detail={"wer": round(wer, 4), "errors": distance, "reference_words": len(reference)},
        )


class BboxIoU:
    """검출 상자의 겹침(IoU).

    정답과 예측 모두 `[x1, y1, x2, y2]` 또는 그 목록. 목록이면 **탐욕적으로 짝을 맞춘 뒤
    평균**한다 — 완전한 헝가리안 매칭은 M6에서 필요해지면 넣는다.
    """

    requires_reference = True

    def __init__(self, name: str = "bbox_iou", *, threshold: float = 0.5,
                 key: str | None = None) -> None:
        self.name = name
        self.threshold = threshold
        self.key = key  # 파싱 결과가 딕셔너리일 때 상자가 든 키

    async def score(self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse) -> ScoreResult:
        if parsed is None or not parsed.ok:
            return ScoreResult(scorer=self.name, score=0.0, passed=False,
                               detail={"reason": "파싱 실패"})

        expected = _boxes(case.expected, self.key)
        actual = _boxes(parsed.value, self.key)
        if not expected:
            return ScoreResult(scorer=self.name, score=0.0, passed=False,
                               detail={"reason": "정답 상자가 없다"})

        remaining = list(actual)
        ious: list[float] = []
        for box in expected:
            if not remaining:
                ious.append(0.0)
                continue
            best = max(range(len(remaining)), key=lambda i: iou(box, remaining[i]))
            ious.append(iou(box, remaining.pop(best)))

        mean = sum(ious) / len(ious)
        return ScoreResult(
            scorer=self.name,
            score=round(mean, 4),
            passed=mean >= self.threshold,
            detail={
                "per_box": [round(v, 4) for v in ious],
                "expected_boxes": len(expected),
                "predicted_boxes": len(actual),
            },
        )


class CountingAccuracy:
    """개수 세기. 정확히 맞으면 1, 아니면 0 — 다만 오차를 허용할 수 있다."""

    requires_reference = True

    def __init__(self, name: str = "counting", *, tolerance: int = 0,
                 key: str | None = None) -> None:
        self.name = name
        self.tolerance = tolerance
        self.key = key

    async def score(self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse) -> ScoreResult:
        if parsed is None or not parsed.ok:
            return ScoreResult(scorer=self.name, score=0.0, passed=False,
                               detail={"reason": "파싱 실패"})

        expected = _number(case.expected, self.key)
        actual = _number(parsed.value, self.key)
        if expected is None or actual is None:
            return ScoreResult(scorer=self.name, score=0.0, passed=False,
                               detail={"reason": "숫자가 아니다",
                                       "expected": case.expected, "actual": parsed.value})

        gap = abs(expected - actual)
        hit = gap <= self.tolerance
        return ScoreResult(
            scorer=self.name,
            score=1.0 if hit else 0.0,
            passed=hit,
            detail={"expected": expected, "actual": actual, "off_by": gap},
        )


# --------------------------------------------------------------------- 도구


def iou(a: list[float], b: list[float]) -> float:
    """`[x1, y1, x2, y2]` 두 상자의 교집합/합집합."""
    ax1, ay1, ax2, ay2 = _ordered(a)
    bx1, by1, bx2, by2 = _ordered(b)

    inter_w = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    inter_h = max(0.0, min(ay2, by2) - max(ay1, by1))
    intersection = inter_w * inter_h
    if intersection <= 0:
        return 0.0

    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - intersection
    return intersection / union if union > 0 else 0.0


def _ordered(box: list[float]) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = (float(v) for v in box[:4])
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def _boxes(value: Any, key: str | None) -> list[list[float]]:
    if isinstance(value, dict):
        value = value.get(key) if key else next(iter(value.values()), None)
    if not isinstance(value, list) or not value:
        return []
    if all(isinstance(v, (int, float)) for v in value):
        return [list(value)]
    return [list(v) for v in value if isinstance(v, list) and len(v) >= 4]


def _number(value: Any, key: str | None) -> float | None:
    if isinstance(value, dict):
        value = value.get(key) if key else next(iter(value.values()), None)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, list):
        return float(len(value))  # 목록이면 개수 자체가 답이다
    if isinstance(value, str):
        try:
            return float(value.strip().replace(",", ""))
        except ValueError:
            return None
    return None


def _token_edit_distance(a: list[str], b: list[str]) -> int:
    """단어 단위 레벤슈타인."""
    if a == b:
        return 0
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, token_a in enumerate(a, start=1):
        current = [i]
        for j, token_b in enumerate(b, start=1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (token_a != token_b))
            )
        previous = current
    return previous[-1]
