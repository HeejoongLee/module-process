"""JsonParser — 모델이 지시를 안 지켰을 때 얼마나 건져내는가."""

import pytest
from mproc.core.testing import make_response
from mproc.parsers import JsonParser, extract_code_blocks
from pydantic import BaseModel

RECEIPT = '{"merchant": "GS25 역삼점", "date": "2026-08-19", "total": 12500}'


def test_응답_전체가_JSON():
    p = JsonParser().parse_text(RECEIPT)
    assert p.ok and p.value["total"] == 12500


def test_인사말과_코드블록에_싸여_있어도_꺼낸다():
    text = (
        "네, 추출 결과입니다.\n\n"
        "```json\n" + RECEIPT + "\n```\n\n"
        "추가로 궁금한 점이 있으시면 말씀해 주세요."
    )
    p = JsonParser().parse_text(text)
    assert p.ok
    assert p.value["merchant"] == "GS25 역삼점"


def test_언어_태그_없는_코드블록():
    p = JsonParser().parse_text("결과:\n```\n" + RECEIPT + "\n```")
    assert p.ok and p.value["date"] == "2026-08-19"


def test_설명_사이에_박힌_객체():
    p = JsonParser().parse_text(f"총액은 다음과 같습니다 {RECEIPT} 이상입니다.")
    assert p.ok and p.value["total"] == 12500


def test_마지막_쉼표를_고친다():
    p = JsonParser().parse_text('{"a": 1, "b": [2, 3,],}')
    assert p.ok and p.value == {"a": 1, "b": [2, 3]}


def test_홑따옴표와_파이썬_리터럴을_고친다():
    p = JsonParser().parse_text("{'ok': True, 'value': None}")
    assert p.ok and p.value == {"ok": True, "value": None}


def test_고치기를_끄면_실패한다():
    p = JsonParser(repair=False).parse_text('{"a": 1,}')
    assert not p.ok and p.error


def test_strict는_추출하지_않는다():
    """'JSON만 출력' 지시를 지켰는지 자체를 측정할 때 쓴다."""
    text = "네, 결과입니다.\n```json\n" + RECEIPT + "\n```"
    assert JsonParser().parse_text(text).ok
    assert not JsonParser(strict=True).parse_text(text).ok


def test_실패는_값으로_돌아온다():
    """예외를 던지면 500건 중 1건 때문에 실행 전체가 죽는다."""
    p = JsonParser().parse_text("죄송합니다. 이미지를 읽을 수 없습니다.")
    assert p.ok is False
    assert p.value is None
    assert p.error


def test_빈_응답():
    p = JsonParser().parse_text("   ")
    assert not p.ok and p.error == "빈 응답"


def test_잘린_코드블록도_건진다():
    """max_tokens에 걸려 닫는 ```가 없는 경우."""
    p = JsonParser().parse_text("```json\n" + RECEIPT)
    assert p.ok and p.value["total"] == 12500


def test_배열_최상위():
    p = JsonParser().parse_text('["삼각김밥", "아메리카노"]')
    assert p.ok and len(p.value) == 2


def test_키만_꺼내기():
    p = JsonParser(key="items").parse_text('{"items": [1, 2], "note": "x"}')
    assert p.ok and p.value == [1, 2]
    assert not JsonParser(key="없는키").parse_text(RECEIPT).ok


class Receipt(BaseModel):
    merchant: str
    date: str
    total: int


def test_스키마_검증():
    p = JsonParser(schema=Receipt).parse_text(RECEIPT)
    assert p.ok
    assert p.value == {"merchant": "GS25 역삼점", "date": "2026-08-19", "total": 12500}
    assert isinstance(p.value, dict), "저장 가능하도록 dict로 정규화한다"


def test_스키마_불일치는_파싱_실패다():
    p = JsonParser(schema=Receipt).parse_text('{"merchant": "GS25", "date": "2026-08-19"}')
    assert not p.ok
    assert "스키마 불일치" in p.error


def test_호출_실패_응답은_파싱하지_않는다():
    resp = make_response(text="", error="ConnectionError: 연결 끊김")
    p = JsonParser().parse(resp)
    assert not p.ok and "호출 실패" in p.error


def test_Parser_프로토콜을_만족한다():
    from mproc.core import Parser

    assert isinstance(JsonParser(), Parser)


def test_코드블록_추출():
    text = "```python\nprint(1)\n```\n```json\n{}\n```"
    assert extract_code_blocks(text, lang="python") == ["print(1)"]
    assert len(extract_code_blocks(text)) == 2


@pytest.mark.parametrize(
    "text",
    [
        '  \ufeff{"a": 1}  ',
        '\n\n{"a": 1}\n\n',
        '```JSON\n{"a": 1}\n```',
    ],
)
def test_지저분한_주변부(text):
    assert JsonParser().parse_text(text).value == {"a": 1}
