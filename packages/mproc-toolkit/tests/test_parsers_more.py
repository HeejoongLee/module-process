"""정규식 파서와 코드 파서.

모델이 JSON을 못 뱉는 과제가 있다. 그때 JSON을 강요하는 것보다 정규식이 낫다.
"""

import re

import pytest
from mproc.core import Parser
from mproc.core.testing import make_response
from mproc.parsers import CodeParser, RegexParser

# --------------------------------------------------------------------- 정규식


def test_문장에서_숫자만_꺼낸다():
    p = RegexParser(r"총액은\s*([\d,]+)\s*원", cast="int")
    out = p.parse_text("확인해 보니 총액은 12,500 원입니다.")
    assert out.ok and out.value == 12500


def test_쉼표와_공백을_정리한다():
    """모델은 12,500 · 12 500 · 12500을 섞어 쓴다."""
    p = RegexParser(r"([\d,\s]+)원", cast="int")
    assert p.parse_text("12,500원").value == 12500
    assert p.parse_text("12 500원").value == 12500


def test_그룹이_없으면_전체_일치():
    p = RegexParser(r"\d{4}-\d{2}-\d{2}")
    assert p.parse_text("날짜는 2026-08-19 입니다").value == "2026-08-19"


def test_이름_있는_그룹():
    p = RegexParser(r"(?P<date>\d{4}-\d{2}-\d{2})", group="date")
    assert p.parse_text("2026-08-19").value == "2026-08-19"


def test_전부_찾기():
    p = RegexParser(r"(\d+)원", find_all=True, cast="int")
    out = p.parse_text("1500원, 2000원, 900원")
    assert out.value == [1500, 2000, 900]


def test_일치가_없으면_실패로_남는다():
    out = RegexParser(r"총액은 (\d+)").parse_text("모르겠습니다")
    assert not out.ok and "일치 없음" in out.error


def test_변환이_실패하면_파싱_실패다():
    out = RegexParser(r"총액은 (.+)", cast="int").parse_text("총액은 열두푼")
    assert not out.ok and "변환 실패" in out.error


def test_대소문자_무시():
    p = RegexParser(r"total:\s*(\d+)", cast="int", flags=re.IGNORECASE)
    assert p.parse_text("TOTAL: 500").value == 500


def test_모르는_변환은_거부한다():
    with pytest.raises(ValueError):
        RegexParser(r"(\d+)", cast="복소수")


def test_호출_실패_응답은_파싱하지_않는다():
    out = RegexParser(r"(\d+)").parse(make_response(text="", error="타임아웃"))
    assert not out.ok and "호출 실패" in out.error


# --------------------------------------------------------------------- 코드


CODE_ANSWER = """설명입니다.

```python
def add(a, b):
    return a + b
```

이렇게 쓰면 됩니다.
"""


def test_코드_블록만_꺼낸다():
    out = CodeParser().parse_text(CODE_ANSWER)
    assert out.ok
    assert out.value == "def add(a, b):\n    return a + b"


def test_언어로_거른다():
    text = "```sql\nSELECT 1\n```\n```python\nprint(1)\n```"
    assert CodeParser(lang="python").parse_text(text).value == "print(1)"
    assert CodeParser(lang="sql").parse_text(text).value == "SELECT 1"
    assert not CodeParser(lang="rust").parse_text(text).ok


def test_여러_블록_중_고르거나_잇는다():
    text = "```\nA\n```\n```\nB\n```"
    assert CodeParser(index=1).parse_text(text).value == "B"
    assert CodeParser(join=True).parse_text(text).value == "A\n\nB"
    assert not CodeParser(index=5).parse_text(text).ok


def test_코드만_답하라고_시킨_경우():
    """블록이 없으면 응답 전체를 코드로 본다."""
    plain = "print('hello')"
    assert not CodeParser().parse_text(plain).ok
    assert CodeParser(fallback_to_text=True).parse_text(plain).value == plain


def test_빈_응답():
    assert not CodeParser().parse_text("  ").ok


def test_프로토콜을_만족한다():
    assert isinstance(RegexParser(r"x"), Parser)
    assert isinstance(CodeParser(), Parser)
