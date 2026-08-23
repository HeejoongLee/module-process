"""mproc.parsers — 응답 원문 → 구조화 값.

| 파서 | 쓰는 곳 |
|---|---|
| JsonParser | 구조화 추출. 코드블록·마지막 쉼표·홑따옴표까지 건져낸다 |
| RegexParser | "총액은 12,500원입니다"에서 숫자만 |
| CodeParser | 설명과 섞여 온 코드 블록만 |

실패도 값으로 돌아온다. 그 비율이 parse_failure_rate가 되고 게이트 항목이 된다.
"""

from mproc.parsers.code_parser import CodeParser
from mproc.parsers.json_parser import JsonParser, extract_code_blocks, extract_json_candidates
from mproc.parsers.regex_parser import RegexParser

__all__ = [
    "JsonParser",
    "RegexParser",
    "CodeParser",
    "extract_code_blocks",
    "extract_json_candidates",
]
