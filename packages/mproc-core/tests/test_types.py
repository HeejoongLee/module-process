"""계약이 실제로 그 계약대로 동작하는지."""

import pytest
from mproc.core import (
    CaseRecord,
    Dataset,
    GateResult,
    GateViolation,
    GenParams,
    MediaPayload,
    ModelRequest,
    ModelResponse,
    ParsedOutput,
    ScoreResult,
    TestCase,
    Usage,
)
from pydantic import ValidationError


def test_모델요청은_프롬프트_한_줄로_끝난다():
    """providers만 설치한 사람이 평가 개념을 몰라도 되어야 한다."""
    req = ModelRequest(prompt="요약해줘")
    assert req.prompt == "요약해줘"
    assert req.system is None
    assert req.media == []
    assert req.params.temperature == 0.0
    assert req.params.max_tokens == 2048
    # 평가 전용 필드는 전부 선택
    assert req.case_id is None
    assert req.prompt_version is None
    assert req.attempt == 0


def test_기본값_컬렉션은_인스턴스마다_독립이다():
    a, b = ModelRequest(prompt="a"), ModelRequest(prompt="b")
    a.media.append(MediaPayload(mime="image/png"))
    a.params.extra["x"] = 1
    assert b.media == []
    assert b.params.extra == {}


def test_응답은_실패해도_값으로_남는다():
    """조용히 사라지면 안 된다 — 실패는 error를 채운 응답으로 돌아온다."""
    resp = ModelResponse(text="", error="ConnectionError: 연결 끊김")
    assert resp.error
    assert resp.text == ""
    assert resp.usage.input_tokens == 0
    assert resp.from_cache is False


def test_프롬프트는_필수다():
    with pytest.raises(ValidationError):
        ModelRequest()  # type: ignore[call-arg]


def test_데이터셋은_버전이_필수다():
    """베이스라인 비교의 전제 조건. 버전 없는 데이터셋은 만들 수 없다."""
    with pytest.raises(ValidationError):
        Dataset(name="golden")  # type: ignore[call-arg]
    assert Dataset(name="golden", version="v4").cases == []


def test_케이스레코드_왕복():
    """results.jsonl 한 줄로 전 과정을 재구성할 수 있어야 한다."""
    rec = CaseRecord(
        run_id="01J8X",
        case_id="receipt_0142",
        request=ModelRequest(prompt="p", prompt_version="receipt/v3"),
        response=ModelResponse(text="t", usage=Usage(input_tokens=1847, output_tokens=142)),
        parsed=ParsedOutput(ok=True, value={"total": 12500}),
        scores=[ScoreResult(scorer="field_exact", score=0.75, passed=False)],
        tags=["편의점"],
    )
    again = CaseRecord.model_validate_json(rec.model_dump_json())
    assert again == rec
    assert again.request.prompt_version == "receipt/v3"
    assert again.parsed.value["total"] == 12500


def test_게이트결과는_exit_code로_번역된다():
    ok = GateResult(passed=True)
    bad = GateResult(
        passed=False,
        violations=[GateViolation(kind="threshold", metric="accuracy", limit=0.92, actual=0.918)],
        newly_failing=["receipt_0142"],
    )
    assert ok.exit_code == 0
    assert bad.exit_code == 1
    assert bad.violations[0].metric == "accuracy"


def test_테스트케이스_기본값():
    c = TestCase(id="c1")
    assert c.media == [] and c.tags == [] and c.expected is None
    assert GenParams().model_dump(exclude_defaults=True) == {}


def test_예외는_자기_상태코드를_안다():
    """RetryPolicy(retry_on=(429, ...))처럼 코드로 적은 정책이 놓치지 않도록."""
    from mproc.core import AuthError, ProviderError, RateLimitError, TimeoutError

    assert RateLimitError("429 Too Many").status_code == 429
    assert TimeoutError("응답 없음").status_code == 408
    assert AuthError("키가 틀렸다").status_code == 401
    assert ProviderError("알 수 없음").status_code is None
    assert RateLimitError("사설 게이트웨이", status_code=529).status_code == 529


def test_이미지_바이트가_들어도_JSON으로_저장된다():
    """UTF-8이 아닌 바이트는 base64로 나간다. 없으면 VLM 레코드를 저장조차 못 한다."""
    jpeg_magic = bytes([0xFF, 0xD8, 0xFF])
    payload = MediaPayload(mime="image/jpeg", data=jpeg_magic, sha256="abc")
    req = ModelRequest(prompt="이 영수증을 읽어줘", media=[payload])

    again = ModelRequest.model_validate_json(req.model_dump_json())
    assert again.media[0].data == jpeg_magic
    assert again.media[0].sha256 == "abc"
