"""페이크가 진짜 프로토콜을 만족하는지 — 이게 경계가 살아 있다는 증거다."""

import pytest
from mproc.core import Provider, RateLimitError
from mproc.core.testing import FakeProvider, make_case, make_request, make_response


def test_페이크는_프로바이더_프로토콜을_만족한다():
    assert isinstance(FakeProvider(), Provider)


async def test_응답을_순서대로_돌려준다():
    p = FakeProvider(responses=["A", "B"], latency_ms=5)
    assert (await p.generate(make_request())).text == "A"
    assert (await p.generate(make_request())).text == "B"
    assert (await p.generate(make_request())).text == "A"  # 순환
    assert p.call_count == 3
    assert p.calls[0].prompt == "질문"


async def test_예외를_회차별로_주입한다():
    """재시도 로직 테스트용 — 첫 번째는 429, 두 번째는 성공."""
    p = FakeProvider(responses=["복구됨"], raises=[RateLimitError("429"), None])
    with pytest.raises(RateLimitError):
        await p.generate(make_request())
    assert (await p.generate(make_request())).text == "복구됨"


async def test_지연은_기록되지만_실제로_기다리지_않는다():
    resp = await FakeProvider(latency_ms=3820).generate(make_request())
    assert resp.latency_ms == 3820


async def test_비용을_흉내낸다():
    p = FakeProvider(cost_per_call=0.0077, input_tokens=1847, output_tokens=142)
    resp = await p.generate(make_request())
    assert resp.cost_usd == 0.0077
    assert resp.usage.input_tokens == 1847
    assert p.estimate_cost(resp.usage) == 0.0077


def test_빌더():
    c = make_case(id="receipt_0142", inputs={"hint": "편의점"}, expected={"total": 12500},
                  tags=["선명"])
    assert c.id == "receipt_0142" and c.tags == ["선명"]
    r = make_response(text="42", input_tokens=10, output_tokens=1)
    assert r.text == "42" and r.usage.output_tokens == 1


def test_빈_응답목록은_거부한다():
    with pytest.raises(ValueError):
        FakeProvider(responses=[])


async def test_요청을_보고_답을_만들_수_있다():
    """호출 순서와 무관하게 결정적이다 — 동시 실행 중에도 결과가 흔들리지 않는다."""
    p = FakeProvider(respond=lambda req: f"답: {req.prompt[::-1]}")
    a = await p.generate(make_request(prompt="가나다"))
    b = await p.generate(make_request(prompt="라마바"))
    c = await p.generate(make_request(prompt="가나다"))
    assert a.text == "답: 다나가"
    assert b.text == "답: 바마라"
    assert c.text == a.text
