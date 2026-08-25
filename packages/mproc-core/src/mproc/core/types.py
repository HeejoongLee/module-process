"""데이터 계약.

두 개의 개념 층이 한 파일에 있다.

1. **모델 호출 계약** — providers · runner · toolkit이 쓴다. 평가 개념이 섞이지 않는다.
2. **평가 계약** — eval이 주로 쓴다.

1층만 필요한 사람(`pip install mproc-providers`)이 2층을 몰라도 되도록,
1층의 어떤 타입도 2층을 참조하지 않는다.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    # 1층 — 모델 호출
    "MediaPayload",
    "MediaRef",
    "GenParams",
    "ModelRequest",
    "Usage",
    "ModelResponse",
    # 2층 — 평가
    "TestCase",
    "Dataset",
    "ParsedOutput",
    "ScoreResult",
    "CaseRecord",
    "RunManifest",
    "GateViolation",
    "GateResult",
]


# --------------------------------------------------------------------------
# 1. 모델 호출 계약
# --------------------------------------------------------------------------


class MediaPayload(BaseModel):
    """프로바이더가 바로 쓸 수 있는 상태의 미디어.

    providers는 media 모듈을 import 하지 않고 이 타입만 받는다 — 경계의 핵심.
    """

    # 이미지 바이트는 UTF-8이 아니다. base64로 직렬화하지 않으면 이 타입이 든 것을
    # **JSON으로 저장조차 할 수 없다** — ModelRequest·CaseRecord를 덤프할 때도 마찬가지다.
    # (실제 저장에서는 바이트를 아예 빼고 지문만 남긴다. storage 쪽 주석 참조.)
    model_config = ConfigDict(ser_json_bytes="base64", val_json_bytes="base64")

    mime: str  # image/png, image/jpeg ...
    data: bytes | None = None  # 인라인 바이트
    url: str | None = None  # 원격 참조를 지원하는 프로바이더용
    sha256: str | None = None  # 캐시 키 재료
    meta: dict[str, Any] = Field(default_factory=dict)  # width/height 등


class MediaRef(BaseModel):
    """아직 로딩되지 않은 참조. 해석은 MediaStore가 한다."""

    kind: Literal["image", "video", "audio"] = "image"
    uri: str  # file:// · https:// · s3://
    sha256: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class GenParams(BaseModel):
    temperature: float = 0.0
    max_tokens: int = 2048
    top_p: float | None = None
    stop: list[str] | None = None
    seed: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)  # 프로바이더 고유 옵션


class ModelRequest(BaseModel):
    prompt: str  # 렌더링 완료된 최종 텍스트
    system: str | None = None
    media: list[MediaPayload] = Field(default_factory=list)
    params: GenParams = Field(default_factory=GenParams)
    # --- 아래는 평가 문맥에서만 채워지는 선택 필드. 단독 사용 시 전부 생략 가능 ---
    case_id: str | None = None
    prompt_version: str | None = None
    attempt: int = 0


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    image_tokens: int = 0


class ModelResponse(BaseModel):
    text: str
    raw: dict[str, Any] = Field(default_factory=dict)  # 프로바이더 원본 — 디버깅 생명줄
    usage: Usage = Field(default_factory=Usage)
    cost_usd: float = 0.0
    latency_ms: int = 0
    ttft_ms: int | None = None  # 스트리밍일 때만
    finish_reason: str | None = None
    provider_meta: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None  # 재시도 소진 후에도 실패하면 채워짐
    from_cache: bool = False
    request_id: str | None = None  # = cache_key


# --------------------------------------------------------------------------
# 2. 평가 계약
# --------------------------------------------------------------------------


class TestCase(BaseModel):
    """평가의 최소 단위. 데이터셋 1행 = TestCase 1개."""

    # pytest가 이 클래스를 테스트 클래스로 오인해 수집하지 않도록.
    # 이 타입을 import 하는 모든 프로젝트에서 같은 경고가 나므로 여기서 한 번에 막는다.
    __test__ = False

    id: str  # 데이터셋 내 안정적 고유 ID (행 번호 금지)
    inputs: dict[str, Any] = Field(default_factory=dict)  # 프롬프트 템플릿에 바인딩될 변수
    media: list[MediaRef] = Field(default_factory=list)  # 비어 있으면 LLM, 있으면 VLM 경로
    expected: Any | None = None  # 정답/레퍼런스. reference-free면 None
    tags: list[str] = Field(default_factory=list)  # 슬라이스 분석용
    meta: dict[str, Any] = Field(default_factory=dict)


class Dataset(BaseModel):
    name: str
    version: str  # 필수. 베이스라인 비교의 전제 조건
    cases: list[TestCase] = Field(default_factory=list)


class ParsedOutput(BaseModel):
    ok: bool
    value: Any | None = None
    error: str | None = None


class ScoreResult(BaseModel):
    scorer: str
    score: float  # 0.0~1.0 정규화 권장
    passed: bool | None = None  # 임계값이 있는 스코어러만
    detail: dict[str, Any] = Field(default_factory=dict)
    reasoning: str | None = None  # LLM judge는 필수
    judge_usage: Usage | None = None  # 심사 비용도 집계 대상


class CaseRecord(BaseModel):
    """results.jsonl 한 줄. 이것만으로 전 과정을 재구성할 수 있어야 한다."""

    run_id: str
    case_id: str
    attempt: int = 0
    request: ModelRequest
    response: ModelResponse
    parsed: ParsedOutput | None = None
    scores: list[ScoreResult] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class RunManifest(BaseModel):
    run_id: str  # ULID
    name: str
    started_at: str  # ISO8601
    finished_at: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)  # 병합 완료된 최종 설정 전체
    config_hash: str = ""
    code_version: str = ""  # git sha 또는 패키지 버전
    dataset: dict[str, str] = Field(default_factory=dict)  # {name, version, size}
    # {type, model, endpoint, key_fingerprint} — 키 원문이 아니라 앞 4자리 지문만
    provider: dict[str, Any] = Field(default_factory=dict)
    prompt_version: str | None = None
    seed: int | None = None
    totals: dict[str, Any] = Field(default_factory=dict)


class GateViolation(BaseModel):
    """게이트가 잡아낸 위반 1건."""

    kind: Literal["threshold", "drift", "regression", "slice", "flip", "contract"]
    metric: str
    limit: Any = None
    actual: Any = None
    message: str = ""


class GateResult(BaseModel):
    """게이트 판정 결과. exit code의 근거.

    `warnings`는 **막지 않되 말해 주는 것**이다. 하락이 신뢰구간 안에 들어 있으면
    그것이 진짜 회귀인지 흔들림인지 이 데이터로는 구별할 수 없다. 막으면 거짓 경보가
    쌓여 게이트를 꺼 버리게 되고, 조용히 넘기면 놓친다. 그래서 통과시키고 남긴다.
    """

    passed: bool
    violations: list[GateViolation] = Field(default_factory=list)
    warnings: list[GateViolation] = Field(default_factory=list)
    newly_failing: list[str] = Field(default_factory=list)  # 통과 → 실패로 뒤집힌 case_id
    newly_passing: list[str] = Field(default_factory=list)

    @property
    def blocked(self) -> bool:
        """비교 자체가 불가능한가. 판정 실패와 비교 불가는 다른 사건이다."""
        return any(v.kind == "contract" for v in self.violations)

    @property
    def exit_code(self) -> int:
        """0 통과 · 1 위반 · 2 비교 불가.

        2를 따로 두는 이유: CI에서 "품질이 나빠졌다"와 "골든셋이 바뀌어 비교할 수
        없다"는 사람이 해야 할 일이 다르다. 같은 1로 뭉뚱그리면 후자를 전자로 읽고
        모델을 되돌리는 헛수고를 한다.
        """
        if self.blocked:
            return 2
        return 0 if self.passed else 1
