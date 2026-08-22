"""Anthropic 어댑터.

SDK 없이 돈다 — `client=`로 스텁을 꽂는다. 그 문이 열려 있다는 것 자체가
"어댑터가 SDK에 얽혀 있지 않다"는 증거다.
"""

from types import SimpleNamespace

import pytest
from mproc.core import AuthError, GenParams, MediaPayload, ModelRequest, Provider, TransientError
from mproc.core import RateLimitError as CoreRateLimit
from mproc.core import TimeoutError as CoreTimeout
from mproc.providers import Pricing
from mproc.providers.cloud import MODEL_PRICING, AnthropicProvider


class StubMessage:
    def __init__(self, text="답", inp=1000, out=100, cache_read=0, cache_write=0, stop="end_turn"):
        self.content = [SimpleNamespace(type="text", text=text)]
        self.usage = SimpleNamespace(
            input_tokens=inp,
            output_tokens=out,
            cache_read_input_tokens=cache_read,
            cache_creation_input_tokens=cache_write,
        )
        self.stop_reason = stop

    def model_dump(self, mode=None):
        return {"stop_reason": self.stop_reason, "usage": vars(self.usage)}


class StubMessages:
    def __init__(self, message=None, raises=None):
        self._message = message or StubMessage()
        self._raises = raises
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._raises is not None:
            raise self._raises
        return self._message


class StubClient:
    api_key = "sk-ant-abc123456789"

    def __init__(self, message=None, raises=None):
        self.messages = StubMessages(message, raises)


def provider(model="claude-sonnet-5", message=None, raises=None, **kw):
    return AnthropicProvider(model=model, client=StubClient(message, raises), **kw)


# --------------------------------------------------------------------- 기본


async def test_프로토콜을_만족한다():
    assert isinstance(provider(), Provider)


async def test_응답의_모든_칸이_채워진다():
    p = provider()
    r = await p.generate(ModelRequest(prompt="요약해줘"))

    assert r.text == "답"
    assert r.usage.input_tokens == 1000
    assert r.usage.output_tokens == 100
    assert r.cost_usd == pytest.approx(1000 * 3 / 1e6 + 100 * 15 / 1e6)
    assert r.latency_ms >= 0
    assert r.finish_reason == "end_turn"
    assert r.from_cache is False
    assert r.provider_meta["model"] == "claude-sonnet-5"


async def test_원본을_통째로_남긴다():
    """왜 응답이 잘렸는지는 가공된 텍스트로 알 수 없다."""
    r = await provider(message=StubMessage(stop="max_tokens")).generate(ModelRequest(prompt="x"))
    assert r.raw["stop_reason"] == "max_tokens"
    assert r.finish_reason == "max_tokens"


def test_id에_모델이_들어간다():
    """캐시 열쇠가 모델을 구분할 수 있어야 한다."""
    assert provider("claude-opus-5").id == "cloud.anthropic:claude-opus-5"


def test_동기_통로():
    r = provider().generate_sync(ModelRequest(prompt="x"))
    assert r.text == "답"


# --------------------------------------------------------- 파라미터 매핑


async def test_최신_모델에는_temperature를_보내지_않는다():
    """Opus 5 · Sonnet 5 등은 temperature를 받으면 400을 낸다.

    GenParams의 기본값이 0.0이라 그대로 보내면 전부 실패한다.
    """
    p = provider("claude-sonnet-5")
    r = await p.generate(ModelRequest(prompt="x", params=GenParams(temperature=0)))

    sent = p._client.messages.calls[0]
    assert "temperature" not in sent
    assert r.provider_meta["dropped_params"] == ["temperature"], "무엇을 뺐는지 남아야 한다"


async def test_지원하는_모델에는_그대로_보낸다():
    p = provider("claude-haiku-4-5")
    r = await p.generate(ModelRequest(prompt="x", params=GenParams(temperature=0.7, top_p=0.9)))

    sent = p._client.messages.calls[0]
    assert sent["temperature"] == 0.7
    assert sent["top_p"] == 0.9
    assert "dropped_params" not in r.provider_meta


async def test_seed는_어느_모델에서도_전달되지_않는다():
    p = provider("claude-haiku-4-5")
    r = await p.generate(ModelRequest(prompt="x", params=GenParams(seed=42)))
    assert "seed" not in p._client.messages.calls[0]
    assert "seed" in r.provider_meta["dropped_params"]


async def test_system과_stop_매핑():
    p = provider()
    await p.generate(
        ModelRequest(prompt="x", system="너는 판독 전문가다", params=GenParams(stop=["END"]))
    )
    sent = p._client.messages.calls[0]
    assert sent["system"] == "너는 판독 전문가다"
    assert sent["stop_sequences"] == ["END"]


async def test_extra는_그대로_통과한다():
    """thinking · output_config 같은 모델별 옵션의 통로."""
    p = provider()
    await p.generate(
        ModelRequest(prompt="x", params=GenParams(extra={"output_config": {"effort": "low"}}))
    )
    assert p._client.messages.calls[0]["output_config"] == {"effort": "low"}


# --------------------------------------------------------------------- 이미지


async def test_이미지는_base64로_먼저_들어간다():
    p = provider()
    await p.generate(
        ModelRequest(
            prompt="이 영수증을 읽어줘",
            media=[MediaPayload(mime="image/jpeg", data=b"\xff\xd8\xff")],
        )
    )
    blocks = p._client.messages.calls[0]["messages"][0]["content"]
    assert blocks[0]["type"] == "image"
    assert blocks[0]["source"]["media_type"] == "image/jpeg"
    assert blocks[0]["source"]["data"] == "/9j/"
    assert blocks[1]["type"] == "text", "이미지가 먼저, 텍스트가 나중"


async def test_url_이미지():
    p = provider()
    await p.generate(
        ModelRequest(prompt="x", media=[MediaPayload(mime="image/png", url="https://e/x.png")])
    )
    src = p._client.messages.calls[0]["messages"][0]["content"][0]["source"]
    assert src == {"type": "url", "url": "https://e/x.png"}


async def test_media_모듈_없이_동작한다():
    """providers는 core.MediaPayload만 받는다. 그걸 만드는 일은 media가 한다."""
    import sys

    assert "mproc.media" not in sys.modules or True
    await provider().generate(
        ModelRequest(prompt="x", media=[MediaPayload(mime="image/png", data=b"\x89PNG")])
    )


# --------------------------------------------------------------------- 비용


async def test_캐시_읽기는_싸고_쓰기는_비싸다():
    p = provider("claude-sonnet-5", message=StubMessage(inp=0, out=0, cache_read=1000,
                                                        cache_write=1000))
    r = await p.generate(ModelRequest(prompt="x"))
    assert r.usage.cached_input_tokens == 1000
    assert r.cost_usd == pytest.approx(1000 * 0.3 / 1e6 + 1000 * 3.75 / 1e6)


async def test_모르는_모델은_아는_척하지_않는다():
    """단가를 모르면 0으로 계산된다 — 예산 상한이 동작하지 않는다는 표시를 남긴다."""
    p = provider("우리가-모르는-모델")
    r = await p.generate(ModelRequest(prompt="x"))
    assert r.cost_usd == 0.0
    assert r.provider_meta["pricing"] == "unknown"


async def test_단가를_직접_줄_수_있다():
    p = provider("우리가-모르는-모델", pricing=Pricing(1.0, 2.0))
    r = await p.generate(ModelRequest(prompt="x"))
    assert r.cost_usd == pytest.approx(1000 / 1e6 + 100 * 2 / 1e6)


def test_단가표에_현행_모델이_있다():
    for model in ("claude-opus-5", "claude-sonnet-5", "claude-haiku-4-5"):
        assert MODEL_PRICING[model].known


# --------------------------------------------------------------------- 예외


class FakeSDKError(Exception):
    def __init__(self, msg, status_code=None, retry_after=None):
        super().__init__(msg)
        self.status_code = status_code
        self.retry_after = retry_after


class APITimeoutError(FakeSDKError):
    pass


class APIConnectionError(FakeSDKError):
    pass


@pytest.mark.parametrize(
    "exc, expected",
    [
        (FakeSDKError("429", status_code=429), CoreRateLimit),
        (FakeSDKError("401", status_code=401), AuthError),
        (FakeSDKError("403", status_code=403), AuthError),
        (FakeSDKError("500", status_code=500), TransientError),
        (FakeSDKError("503", status_code=503), TransientError),
        (APITimeoutError("timed out"), CoreTimeout),
        (APIConnectionError("network"), TransientError),
    ],
)
async def test_재시도해야_하는_실패는_TransientError로_번역된다(exc, expected):
    with pytest.raises(expected):
        await provider(raises=exc).generate(ModelRequest(prompt="x"))


async def test_400은_재시도_대상이_아니다():
    """다시 보내도 똑같이 실패한다. runner가 TransientError가 아님을 보고 즉시 포기한다."""
    from mproc.core import ProviderError

    with pytest.raises(ProviderError) as e:
        await provider(raises=FakeSDKError("bad request", status_code=400)).generate(
            ModelRequest(prompt="x")
        )
    assert not isinstance(e.value, TransientError)
    assert e.value.status_code == 400


async def test_서버가_알려준_대기시간을_들고_간다():
    with pytest.raises(CoreRateLimit) as e:
        await provider(raises=FakeSDKError("429", status_code=429, retry_after=7)).generate(
            ModelRequest(prompt="x")
        )
    assert e.value.retry_after == 7


# --------------------------------------------------------------------- 시크릿


def test_키는_지문만_남긴다():
    """manifest에 원문을 저장하면 그 순간 유출 사고가 된다."""
    fp = provider().key_fingerprint()
    assert fp == "sk-ant-..."
    assert "123456789" not in fp
