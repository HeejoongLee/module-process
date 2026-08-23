"""프롬프트 렌더링 — 변수가 비면 조용히 넘어가면 안 된다."""

import pytest
from mproc.core import PromptRenderer
from mproc.core.testing import make_case
from mproc.prompts import PromptTemplate


def test_변수를_채운다():
    tpl = PromptTemplate("영수증: {{ receipt }}\n힌트: {{ hint }}", version="receipt/v1")
    system, prompt = tpl.render(make_case(inputs={"receipt": "GS25", "hint": "편의점"}))
    assert prompt == "영수증: GS25\n힌트: 편의점"
    assert system is None


def test_없는_변수는_시끄럽게_실패한다():
    """빈 문자열로 조용히 넘어가면 '참고: ' 뒤가 텅 빈 프롬프트가 모델에게 간다."""
    tpl = PromptTemplate("힌트: {{ 없는변수 }}")
    with pytest.raises(ValueError) as e:
        tpl.render(make_case(inputs={}))
    assert "렌더링 실패" in str(e.value)


def test_케이스_메타도_쓸_수_있다():
    tpl = PromptTemplate("{{ case_id }} / 태그 {{ tags | join(',') }} / 미디어 {{ media_count }}")
    _, prompt = tpl.render(make_case(id="c9", tags=["흐림", "편의점"]))
    assert prompt == "c9 / 태그 흐림,편의점 / 미디어 0"


def test_조건문이_동작한다():
    tpl = PromptTemplate("{% if hint %}참고: {{ hint }}{% else %}참고 없음{% endif %}")
    assert tpl.render(make_case(inputs={"hint": "편의점"}))[1] == "참고: 편의점"
    assert tpl.render(make_case(inputs={"hint": ""}))[1] == "참고 없음"


def test_시스템_프롬프트도_템플릿이다():
    tpl = PromptTemplate("질문: {{ q }}", system="너는 {{ role }}이다")
    system, prompt = tpl.render(make_case(inputs={"q": "총액은?", "role": "판독 전문가"}))
    assert system == "너는 판독 전문가이다"
    assert prompt == "질문: 총액은?"


def test_버전을_경로에서_딴다(tmp_path):
    """prompts/receipt/v3.jinja → receipt/v3. 이 태그가 결과 기록에 그대로 남는다."""
    d = tmp_path / "prompts" / "receipt"
    d.mkdir(parents=True)
    (d / "v3.jinja").write_text("{{ q }}", encoding="utf-8")
    assert PromptTemplate.from_file(d / "v3.jinja").version == "receipt/v3"


def test_버전을_안_주면_내용_지문을_쓴다():
    """없는 것보다 낫다 — 적어도 그때와 지금이 같은 프롬프트인지는 답할 수 있다."""
    a = PromptTemplate("같은 내용")
    b = PromptTemplate("같은 내용")
    c = PromptTemplate("다른 내용")
    assert a.version == b.version != c.version
    assert a.version.startswith("sha256:")


def test_공통_변수를_넣을_수_있다():
    tpl = PromptTemplate("{{ service }}의 {{ q }}", extra={"service": "영수증인식"})
    assert tpl.render(make_case(inputs={"q": "총액"}))[1] == "영수증인식의 총액"


def test_프로토콜을_만족한다():
    assert isinstance(PromptTemplate("x"), PromptRenderer)


def test_앞뒤_공백은_정리한다():
    tpl = PromptTemplate("\n\n  질문: {{ q }}  \n\n")
    assert tpl.render(make_case(inputs={"q": "1"}))[1] == "질문: 1"
