# `mproc-core` 계약 명세

> `docs/PLAN.md`의 부속 문서 · v0.2
> **이 파일이 곧 `mproc-core` 패키지다.** 5개 배포 패키지가 공유하는 유일한 의존이며,
> 여기 정의된 타입과 프로토콜이 모듈 간 유일한 접점이다.
> 이것이 확정되면 각 패키지는 서로를 몰라도 병렬로 구현할 수 있다.

## 0. `core`의 제약

| 규칙 | 이유 |
|------|------|
| 런타임 의존은 **pydantic 하나** | core가 무거우면 5개 패키지가 전부 무거워진다 |
| **로직을 넣지 않는다** — 타입 · 프로토콜 · 해시 함수 · 페이크만 | 로직이 들어가면 core가 프레임워크가 되고, 그 순간 "떼어 쓸 수 있다"가 거짓이 된다 |
| 1.0 이후 **append-only** | 필드 삭제·타입 변경 금지. 신규 필드는 항상 기본값을 갖는다 |
| 다른 `mproc.*`를 import 하지 않는다 | `.importlinter`의 `core-is-leaf` 계약으로 강제 |

---

## 1. 모델 호출 계약 (`core/types.py`)

`mproc-providers` · `mproc-runner` · `mproc-toolkit`가 쓰는 부분. 평가 개념이 전혀 섞이지 않는다.

```python
from typing import Any, Literal
from pydantic import BaseModel, Field

class MediaPayload(BaseModel):
    """프로바이더가 바로 쓸 수 있는 상태의 미디어.
    providers는 media 모듈을 import 하지 않고 이 타입만 받는다 — 경계의 핵심."""
    mime: str                         # image/png, image/jpeg ...
    data: bytes | None = None         # 인라인 바이트
    url: str | None = None            # 원격 참조를 지원하는 프로바이더용
    sha256: str | None = None         # 캐시 키 재료
    meta: dict[str, Any] = Field(default_factory=dict)   # width/height 등

class MediaRef(BaseModel):
    """아직 로딩되지 않은 참조. 해석은 MediaStore가 한다."""
    kind: Literal["image", "video", "audio"] = "image"
    uri: str                          # file:// · https:// · s3://
    sha256: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)

class GenParams(BaseModel):
    temperature: float = 0.0
    max_tokens: int = 2048
    top_p: float | None = None
    stop: list[str] | None = None
    seed: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)   # 프로바이더 고유 옵션

class ModelRequest(BaseModel):
    prompt: str                       # 렌더링 완료된 최종 텍스트
    system: str | None = None
    media: list[MediaPayload] = []
    params: GenParams = GenParams()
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
    raw: dict[str, Any] = Field(default_factory=dict)   # 프로바이더 원본 — 디버깅 생명줄
    usage: Usage = Usage()
    cost_usd: float = 0.0
    latency_ms: int = 0
    ttft_ms: int | None = None        # 스트리밍일 때만
    finish_reason: str | None = None
    provider_meta: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None          # 재시도 소진 후에도 실패하면 채워짐
    from_cache: bool = False
    request_id: str | None = None     # = cache_key
```

> `ModelRequest`의 평가 전용 필드가 **전부 선택**인 것이 중요하다.
> `mproc-providers`만 설치한 사람은 `ModelRequest(prompt="...")` 한 줄로 끝내야 한다.

---

## 2. 평가 계약 (`core/types.py`)

`mproc-eval`이 주로 쓰는 부분. 위 타입들과 파일은 같지만 개념 층이 다르다.

```python
class TestCase(BaseModel):
    """평가의 최소 단위. 데이터셋 1행 = TestCase 1개."""
    id: str                           # 데이터셋 내 안정적 고유 ID (행 번호 금지)
    inputs: dict[str, Any]            # 프롬프트 템플릿에 바인딩될 변수
    media: list[MediaRef] = []        # 비어 있으면 LLM, 있으면 VLM 경로
    expected: Any | None = None       # 정답/레퍼런스. reference-free면 None
    tags: list[str] = []              # 슬라이스 분석용 (난이도·카테고리·언어)
    meta: dict[str, Any] = Field(default_factory=dict)

class Dataset(BaseModel):
    name: str
    version: str                      # 필수. 베이스라인 비교의 전제 조건
    cases: list[TestCase]

class ParsedOutput(BaseModel):
    ok: bool
    value: Any | None = None
    error: str | None = None

class ScoreResult(BaseModel):
    scorer: str
    score: float                      # 0.0~1.0 정규화 권장
    passed: bool | None = None        # 임계값이 있는 스코어러만
    detail: dict[str, Any] = Field(default_factory=dict)
    reasoning: str | None = None      # LLM judge는 필수
    judge_usage: Usage | None = None  # 심사 비용도 집계 대상

class CaseRecord(BaseModel):
    """results.jsonl 한 줄. 이것만으로 전 과정을 재구성할 수 있어야 한다."""
    run_id: str
    case_id: str
    attempt: int
    request: ModelRequest
    response: ModelResponse
    parsed: ParsedOutput | None = None
    scores: list[ScoreResult] = []
    tags: list[str] = []

class RunManifest(BaseModel):
    run_id: str                       # ULID
    name: str
    started_at: str                   # ISO8601
    finished_at: str | None = None
    config: dict[str, Any]            # 병합 완료된 최종 설정 전체
    config_hash: str
    code_version: str                 # git sha 또는 패키지 버전
    dataset: dict[str, str]           # {name, version, size}
    provider: dict[str, Any]          # {type, model, endpoint, key_fingerprint}
    prompt_version: str | None = None
    seed: int | None = None
    totals: dict[str, Any] = Field(default_factory=dict)
```

---

## 3. 프로토콜 (`core/protocols.py`)

패키지 의존을 없애는 장치. **구현이 아니라 이 프로토콜에 의존한다.**

```python
from typing import Protocol, Iterable, Any

class Provider(Protocol):
    id: str
    async def generate(self, req: ModelRequest) -> ModelResponse: ...
    def estimate_cost(self, usage: Usage) -> float: ...

class MediaStore(Protocol):
    async def resolve(self, ref: MediaRef) -> MediaRef: ...       # sha256/meta 채움
    async def to_payload(self, ref: MediaRef) -> MediaPayload: ...

class DatasetSource(Protocol):
    def load(self) -> Dataset: ...

class PromptRenderer(Protocol):
    version: str
    def render(self, case: TestCase) -> tuple[str | None, str]: ...   # (system, prompt)

class Parser(Protocol):
    def parse(self, resp: ModelResponse) -> ParsedOutput: ...

class Scorer(Protocol):
    name: str
    requires_reference: bool
    async def score(self, case: TestCase, parsed: ParsedOutput,
                    resp: ModelResponse) -> ScoreResult: ...

class Aggregator(Protocol):
    def aggregate(self, records: Iterable[CaseRecord]) -> dict[str, Any]: ...

class ResultStore(Protocol):
    def open_run(self, manifest: RunManifest) -> None: ...
    def append(self, record: CaseRecord) -> None: ...
    def completed_keys(self, run_id: str) -> set[str]: ...   # 재개용
    def close_run(self, totals: dict[str, Any]) -> None: ...

class Reporter(Protocol):
    def render(self, run_ids: list[str], out_path: str) -> str: ...

class Gate(Protocol):
    def evaluate(self, current: dict, baseline: dict) -> "GateResult": ...
```

**`async`인 것과 아닌 것**: 실제 I/O가 있는 것만(`Provider` · `MediaStore` · `Scorer`).
데이터 로딩·파싱·집계는 동기로 유지해 테스트를 단순하게 만든다.

### 3.1 주입 지점 — 이것이 경계를 지킨다

| 주입받는 쪽 | 받는 타입 | 없었다면 생겼을 패키지 의존 |
|-------------|-----------|------------------------------|
| `runner.Engine(provider=...)` | `Provider` | runner → providers |
| `scorers.judge.LLMJudge(provider=...)` | `Provider` | eval → providers |
| `prompts.Renderer(media_store=...)` | `MediaStore` | toolkit 내부 결합 |
| `experiments.Sweep(engine=...)` | `Engine` | (허용된 예외) |

---

## 4. `core.testing` — 페이크 (extra: `testing`)

각 패키지가 **다른 패키지 없이** 자기 테스트를 돌리기 위한 최소 도구.

```python
from mproc.core.testing import FakeProvider, make_case, make_response

# 고정 응답 / 시퀀스 / 예외 주입 / 지연 시뮬레이션
p = FakeProvider(responses=["A", "B"], latency_ms=5)
p = FakeProvider(raises=[RateLimitError(), None])     # 재시도 로직 테스트용

case = make_case(id="c1", inputs={"q": "..."}, expected="42")
resp = make_response(text="42", input_tokens=10, output_tokens=1)
```

`FakeProvider`는 `Provider` 프로토콜을 만족한다. 따라서 `mproc-runner`의 테스트는
`mproc-providers`를 설치하지 않고도 전부 통과해야 한다. **이것이 경계가 살아 있다는 증거다.**

---

## 5. 예외 (`core/errors.py`)

```python
class MprocError(Exception): ...
class ProviderError(MprocError): ...          # 하위: RateLimitError, TimeoutError, AuthError
class TransientError(ProviderError): ...      # 재시도 대상 표식
class BudgetExceeded(MprocError): ...
class ContractViolation(MprocError): ...       # dataset_version 불일치 등
```

각 패키지는 자기 예외를 `MprocError` 하위에서 파생시킨다.
`runner`의 재시도 판단은 예외 클래스가 `TransientError`인지만 본다 — 프로바이더별 코드를 모른다.

---

## 6. 해시 규칙 (`core/hashing.py`)

```python
def cache_key(provider_id: str, model: str, params: GenParams,
              system: str | None, prompt: str,
              media_sha: list[str], prompt_version: str | None,
              attempt: int) -> str: ...
```

**D2 결정 사항.** 이 함수의 입력 목록을 바꾸면 기존 캐시가 전부 무효가 되므로,
`core`의 append-only 규칙이 여기에도 적용된다. 변경이 필요하면 `cache_key_v2`를 추가한다.

---

## 7. 러너 실행 규칙 (`mproc-runner`)

```
for req in requests:
    key = cache_key(...)
    if key in completed:                # 재개: 이미 끝난 건 건너뜀
        continue
    if key in cache and cache_enabled:
        resp = cache.get(key); resp.from_cache = True
    else:
        resp = await with_retry(provider.generate, req)   # 지수 백오프 + 지터
        cache.put(key, resp)
    budget.charge(resp.cost_usd, resp.usage)              # 초과 시 BudgetExceeded
    yield resp
```

| 보장 | 내용 |
|------|------|
| 동시성 | 프로바이더별 상한을 따로 건다 — 클라우드 8, 자체 호스팅 32 등 |
| 재시도 | `TransientError`만. 4xx(입력 오류)는 재시도하지 않고 기록만 남긴다 |
| 실패 보존 | 실패해도 `error`를 채운 응답을 반환한다. 조용히 사라지면 안 된다 |
| 캐시 제어 | `cache_mode` = read_write / read_only / off / refresh |

> `runner`는 채점을 모른다. `ModelResponse`를 흘려보낼 뿐이고,
> 그것을 `CaseRecord`로 엮는 일은 `mproc-eval`이 한다.

---

## 8. 게이트 판정 규칙 (`mproc-eval/gates`)

```yaml
gate:
  baseline: baselines/qa_v4.json
  thresholds:
    accuracy:           { min: 0.92 }
    parse_failure_rate: { max: 0.02 }
    p95_latency_ms:     { max: 3000 }
  drift:
    accuracy: { max_drop: 0.02 }      # 베이스라인 대비 절대 하락 허용치
  regression:
    max_newly_failing: 0              # 통과 → 실패로 뒤집힌 케이스 수
```

판정 순서: **dataset_version 일치 확인 → thresholds → drift → regression**.
하나라도 위반하면 exit 1 + 위반 항목과 회귀 케이스 ID 목록을 출력한다.
버전이 다르면 `ContractViolation`을 던지고 비교 자체를 거부한다.

---

## 9. CLI 표면 (`mproc-eval/cli`)

| 명령 | 용도 |
|------|------|
| `mproc run <config>` | 단일 실행 |
| `mproc replay <run_id> --scorers ...` | 저장된 응답으로 **채점만** 재실행 (모델 호출 없음) |
| `mproc sweep <sweep>` | 매트릭스 실행 (모델 × 프롬프트 × 파라미터) |
| `mproc compare <a> <b>` | 두 실행 diff — 개선 / 회귀 케이스 목록 |
| `mproc report <run_id...> -o out.html` | 리더보드 · 상세 리포트 |
| `mproc gate <run_id> --baseline <path>` | CI 판정 (exit code) |
| `mproc baseline promote <run_id>` | 현재 실행을 새 베이스라인으로 승격 |

CLI는 `mproc-eval`에만 있다. `mproc-providers`나 `mproc-runner`만 설치한 사용자는
CLI를 받지 않으며, 받을 이유도 없다.
