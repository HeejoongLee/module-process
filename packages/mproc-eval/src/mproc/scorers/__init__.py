"""mproc.scorers — 채점.

| 갈래 | 예 | 비용 |
|---|---|---|
| rule | 정답과 같은가, 형식이 맞나, 3초 안에 왔나, 1원 오차는 봐주기 | 0 |
| text | 편집 거리, ROUGE-L, 단어 F1 | 0 |
| vlm | 글자 인식 오류율(CER·WER), 상자 겹침(IoU), 개수 세기 | 0 |
| judge | 다른 모델에게 물어보기 | **비쌈** (M6) |
| safety | 개인정보 유출, 거절, 탈옥 성공 | 0~적음 (M6) |

**대부분은 공짜 규칙으로 끝난다.** LLM 심사는 정답을 미리 적을 수 없을 때의 최후 수단이다.
"""

from mproc.scorers.rule import (
    Contains,
    ExactMatch,
    FieldExact,
    JsonSchema,
    LatencyBudget,
    NumericTolerance,
    ParseOk,
    RegexMatch,
)
from mproc.scorers.text import EditSimilarity, RougeL, TokenF1
from mproc.scorers.vlm import BboxIoU, CharErrorRate, CountingAccuracy, WordErrorRate

__all__ = [
    # rule
    "ExactMatch",
    "FieldExact",
    "Contains",
    "RegexMatch",
    "LatencyBudget",
    "ParseOk",
    "NumericTolerance",
    "JsonSchema",
    # text
    "EditSimilarity",
    "RougeL",
    "TokenF1",
    # vlm
    "CharErrorRate",
    "WordErrorRate",
    "BboxIoU",
    "CountingAccuracy",
]
