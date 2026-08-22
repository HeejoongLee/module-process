"""캐시 열쇠 규칙 — D2. 여기가 틀리면 실험 결과가 조용히 거짓이 된다."""

from mproc.core import GenParams, cache_key, config_hash, sha256_bytes


def key(**kw):
    base = dict(
        provider_id="cloud.anthropic",
        model="claude-sonnet-5",
        params=GenParams(),
        system=None,
        prompt="영수증에서 총액을 뽑아줘",
        media_sha=["a3f1c9"],
        prompt_version="receipt/v3",
    )
    base.update(kw)
    return cache_key(**base)


def test_같은_질문이면_같은_열쇠():
    assert key() == key()
    assert len(key()) == 64


def test_프롬프트가_바뀌면_열쇠도_바뀐다():
    """이게 깨지면 옛 프롬프트의 답을 새 프롬프트 결과로 착각한다."""
    assert key() != key(prompt="영수증에서 총액만 숫자로 뽑아줘")


def test_결과에_영향을_주는_모든_것이_열쇠에_들어간다():
    assert key() != key(provider_id="selfhosted.vllm")
    assert key() != key(model="claude-opus-5")
    assert key() != key(params=GenParams(temperature=0.7))
    assert key() != key(system="너는 판독 전문가다")
    assert key() != key(media_sha=["deadbeef"])
    assert key() != key(prompt_version="receipt/v4")


def test_이미지_순서가_바뀌면_다른_질문이다():
    assert key(media_sha=["a", "b"]) != key(media_sha=["b", "a"])


def test_기본값과_명시값은_같은_열쇠다():
    """신규 파라미터가 기본값을 갖고 추가돼도 기존 열쇠가 유지되는 근거."""
    assert key(params=GenParams()) == key(params=GenParams(temperature=0.0, max_tokens=2048))


def test_재시도는_같은_열쇠를_쓴다():
    """attempt는 열쇠에 없다 — 넣으면 재시도마다 캐시가 빗나간다.

    시그니처에 attempt가 없다는 사실 자체가 계약이다.
    """
    import inspect

    assert "attempt" not in inspect.signature(cache_key).parameters


def test_설정_지문은_키_순서에_흔들리지_않는다():
    assert config_hash({"a": 1, "b": 2}) == config_hash({"b": 2, "a": 1})


def test_바이트_지문():
    assert sha256_bytes(b"") == (
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )
