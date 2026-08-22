"""mproc.parsers — 응답 원문 → 구조화 값.

```python
# pip install mproc-toolkit
from mproc.parsers import JsonParser

parsed = JsonParser(schema=MySchema).parse_text(llm_output)
if not parsed.ok:
    log.warning("파싱 실패: %s", parsed.error)
```

정규식·코드블록 파서는 M4에서 채운다.
"""

from mproc.parsers.json_parser import JsonParser, extract_code_blocks, extract_json_candidates

__all__ = ["JsonParser", "extract_code_blocks", "extract_json_candidates"]
