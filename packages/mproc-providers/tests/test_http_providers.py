"""selfhosted · service 어댑터.

httpx의 MockTransport를 쓴다 — 소켓은 안 열지만 **요청 직렬화는 진짜로 거친다.**
스텁 객체로 흉내 내는 것보다 실제 동작에 가깝다.
"""

import json

import httpx
import pytest
from mproc.core import AuthError, GenParams, MediaPayload, ModelRequest, Provider, TransientError
from mproc.core import RateLimitError as CoreRateLimit
from mproc.providers.selfhosted import OllamaProvider, OpenAICompatProvider
from mproc.providers.service import HttpEndpointProvider

BASE = "http://localhost:8000/v1"


def transport(handler):
    return httpx.MockTransport(handler)


def client_for(handler, base_url=BASE):
    return httpx.AsyncClient(transport=transport(handler), base_url=base_url)


def openai_response(text="답", prompt_tokens=1847, completion_tokens=142, finish="stop"):
    def handler(request: httpx.Request) -> httpx.Response:
        handler.last = json.loads(request.content)
        handler.path = request.url.path
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "choices": [{"message": {"content": text}, "finish_reason": finish}],
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                },
            },
        )

    return handler


def status_handler(code, body="에러"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(code, text=body)

    return handler


# =============================================================== selfhosted


async def test_프로토콜을_만족한다():
    assert isinstance(OpenAICompatProvider(BASE, "qwen", client=client_for(openai_response())),
                      Provider)


async def test_응답의_모든_칸이_채워진다():
    handler = openai_response()
    p = OpenAICompatProvider(BASE, "qwen2.5-vl", client=client_for(handler))
    r = await p.generate(ModelRequest(prompt="요약해줘"))

    assert r.text == "답"
    assert r.usage.input_tokens == 1847
    assert r.usage.output_tokens == 142
    assert r.finish_reason == "stop"
    assert r.latency_ms >= 0
    assert r.cost_usd == 0.0, "자체 호스팅은 토큰 단가가 0이다"
    assert r.raw["id"] == "chatcmpl-1", "원본을 통째로 남긴다"
    assert handler.path.endswith("/chat/completions")


async def test_요청_모양이_OpenAI_규격이다():
    handler = openai_response()
    p = OpenAICompatProvider(BASE, "qwen", client=client_for(handler))
    await p.generate(
        ModelRequest(
            prompt="총액은?",
            system="너는 판독 전문가다",
            params=GenParams(temperature=0.2, max_tokens=512, stop=["END"], seed=42),
        )
    )
    body = handler.last
    assert body["model"] == "qwen"
    assert body["messages"][0] == {"role": "system", "content": "너는 판독 전문가다"}
    assert body["messages"][1]["content"] == "총액은?"
    assert body["temperature"] == 0.2 and body["max_tokens"] == 512
    assert body["stop"] == ["END"]
    assert body["seed"] == 42, "자체 호스팅은 seed를 받는다 — 재현성의 근거"


async def test_이미지는_data_uri_블록으로_들어간다():
    handler = openai_response()
    p = OpenAICompatProvider(BASE, "qwen-vl", client=client_for(handler))
    await p.generate(
        ModelRequest(
            prompt="이 영수증을 읽어줘",
            media=[MediaPayload(mime="image/jpeg", data=b"\xff\xd8\xff")],
        )
    )
    content = handler.last["messages"][0]["content"]
    assert content[0]["type"] == "image_url"
    assert content[0]["image_url"]["url"] == "data:image/jpeg;base64,/9j/"
    assert content[1]["type"] == "text"


async def test_원격_URL_이미지는_그대로_넘긴다():
    handler = openai_response()
    p = OpenAICompatProvider(BASE, "qwen-vl", client=client_for(handler))
    await p.generate(
        ModelRequest(prompt="x", media=[MediaPayload(mime="image/png", url="https://e/a.png")])
    )
    assert handler.last["messages"][0]["content"][0]["image_url"]["url"] == "https://e/a.png"


async def test_이미지가_없으면_문자열_그대로():
    handler = openai_response()
    p = OpenAICompatProvider(BASE, "qwen", client=client_for(handler))
    await p.generate(ModelRequest(prompt="텍스트만"))
    assert handler.last["messages"][0]["content"] == "텍스트만"


async def test_GPU_시간으로_비용을_환산한다():
    """토큰이 공짜여도 GPU 시간은 공짜가 아니다."""
    p = OpenAICompatProvider(
        BASE, "qwen", client=client_for(openai_response()), gpu_usd_per_hour=3.6
    )
    r = await p.generate(ModelRequest(prompt="x"))
    assert r.provider_meta["cost_basis"] == "gpu_time"
    assert r.cost_usd == pytest.approx(r.latency_ms / 1000 / 3600 * 3.6)


@pytest.mark.parametrize(
    "code, expected",
    [(429, CoreRateLimit), (500, TransientError), (503, TransientError), (401, AuthError)],
)
async def test_HTTP_오류를_core_예외로_번역한다(code, expected):
    p = OpenAICompatProvider(BASE, "qwen", client=client_for(status_handler(code)))
    with pytest.raises(expected):
        await p.generate(ModelRequest(prompt="x"))


async def test_400은_재시도_대상이_아니다():
    from mproc.core import ProviderError

    p = OpenAICompatProvider(BASE, "qwen", client=client_for(status_handler(400)))
    with pytest.raises(ProviderError) as e:
        await p.generate(ModelRequest(prompt="x"))
    assert not isinstance(e.value, TransientError)


def test_ollama는_포트만_다르다():
    p = OllamaProvider("llama3.2")
    assert p.base_url == "http://localhost:11434/v1"
    assert p.id == "selfhosted.ollama:llama3.2"


# =============================================================== service


def service_response(payload, code=200):
    def handler(request: httpx.Request) -> httpx.Response:
        handler.last = json.loads(request.content)
        handler.headers = dict(request.headers)
        handler.path = request.url.path
        return httpx.Response(code, json=payload)

    return handler


async def test_서비스_응답에서_답을_꺼낸다():
    handler = service_response({"result": {"text": '{"total": 12500}', "ok": True}})
    p = HttpEndpointProvider(
        "http://svc.local",
        path="/v1/extract",
        text_path="result.text",
        client=client_for(handler, "http://svc.local"),
    )
    r = await p.generate(ModelRequest(prompt="영수증을 읽어줘"))

    assert r.text == '{"total": 12500}'
    assert r.raw["result"]["ok"] is True, "원본을 통째로 남긴다"
    assert r.provider_meta["black_box"] is True
    assert handler.path == "/v1/extract"


async def test_요청_모양을_설정으로_맞춘다():
    handler = service_response({"text": "ok"})
    p = HttpEndpointProvider(
        "http://svc.local",
        path="/extract",
        body={"instruction": "{prompt}", "image": "{media_data_uri}", "meta": {"id": "{case_id}"}},
        text_path="text",
        client=client_for(handler, "http://svc.local"),
    )
    await p.generate(
        ModelRequest(
            prompt="총액은?",
            case_id="receipt_0142",
            media=[MediaPayload(mime="image/png", data=b"\x89PNG")],
        )
    )
    assert handler.last["instruction"] == "총액은?"
    assert handler.last["image"].startswith("data:image/png;base64,")
    assert handler.last["meta"]["id"] == "receipt_0142"


async def test_기본_요청_모양():
    handler = service_response({"text": "ok"})
    p = HttpEndpointProvider(
        "http://svc.local", text_path="text", client=client_for(handler, "http://svc.local")
    )
    await p.generate(ModelRequest(prompt="질문", system="시스템"))
    assert handler.last == {"prompt": "질문", "system": "시스템"}


async def test_토큰_수를_알려주면_받아_적는다():
    handler = service_response({"text": "ok", "usage": {"input_tokens": 100, "output_tokens": 7}})
    p = HttpEndpointProvider(
        "http://svc.local",
        text_path="text",
        usage_path="usage",
        client=client_for(handler, "http://svc.local"),
    )
    r = await p.generate(ModelRequest(prompt="x"))
    assert r.usage.input_tokens == 100 and r.usage.output_tokens == 7


async def test_토큰_수를_모르면_0으로_둔다():
    """모르는 것을 지어내지 않는다. 정직한 0이다."""
    p = HttpEndpointProvider(
        "http://svc.local",
        text_path="text",
        client=client_for(service_response({"text": "ok"}), "http://svc.local"),
    )
    r = await p.generate(ModelRequest(prompt="x"))
    assert r.usage.input_tokens == 0 and r.cost_usd == 0.0


async def test_JSON이_아닌_응답():
    def handler(request):
        return httpx.Response(200, text="그냥 텍스트")

    p = HttpEndpointProvider("http://svc.local", client=client_for(handler, "http://svc.local"))
    r = await p.generate(ModelRequest(prompt="x"))
    assert r.text == "그냥 텍스트"


async def test_경로가_없으면_응답_전체를_답으로_본다():
    p = HttpEndpointProvider(
        "http://svc.local",
        client=client_for(service_response({"a": 1}), "http://svc.local"),
    )
    r = await p.generate(ModelRequest(prompt="x"))
    assert json.loads(r.text) == {"a": 1}


async def test_인증_헤더는_지문만_남긴다():
    handler = service_response({"text": "ok"})
    p = HttpEndpointProvider(
        "http://svc.local",
        text_path="text",
        headers={"Authorization": "Bearer secret-token-123456"},
        client=client_for(handler, "http://svc.local"),
    )
    await p.generate(ModelRequest(prompt="x"))
    assert "secret-token-123456" not in p.key_fingerprint()


async def test_서비스_오류도_core_예외가_된다():
    p = HttpEndpointProvider(
        "http://svc.local", client=client_for(status_handler(503), "http://svc.local")
    )
    with pytest.raises(TransientError):
        await p.generate(ModelRequest(prompt="x"))
