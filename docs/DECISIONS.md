# 결정 기록

> 되돌리기 어려운 결정과 그 근거 · 마지막 갱신 2026-08-23 (M1)
> "왜 이렇게 했더라"를 3주 뒤에 답하기 위한 문서다. 새 결정은 아래에 덧붙인다.

---

## D1 · 패키지 네임스페이스 이름 — `mproc` (확정)

**결정**: `mproc`. 배포명은 `mproc-core` · `mproc-providers` · `mproc-runner` ·
`mproc-toolkit` · `mproc-eval`, import 경로는 `mproc.*` 하나로 유지한다.

**근거**: 설계 문서 전체가 이미 이 이름으로 쓰였고, 짧고 타이핑하기 쉽다.
바꿀 이유가 나타나지 않았다.

**남은 확인**: **PyPI에 `mproc-*` 이름이 비어 있는지 첫 배포 직전에 확인해야 한다.**
아직 확인하지 않았다. 사내 인덱스에만 올린다면 확인 없이 진행해도 된다.

**되돌리는 비용**: 지금은 일괄 치환으로 끝난다(배포 전, 사용자 0). 첫 배포 이후에는
남의 코드에 박히므로 사실상 불가능하다.

---

## D2 · 캐시 열쇠 구성 (확정)

**결정**: `mproc.core.hashing.cache_key()`의 입력은 다음 7개다.

```
provider_id · model · params · system · prompt · media_sha[] · prompt_version
```

**들어가는 이유**: 결과에 영향을 주는 모든 것이 열쇠에 있어야 한다. 하나라도 빠지면
**옛 조건에서 받은 답을 새 조건의 결과로 착각한다.** 프롬프트를 고쳤는데 열쇠가 그대로면
실험 결과가 통째로 거짓이 된다.

### `attempt`를 뺐다 — 초안에서 바꾼 유일한 항목

`docs/INTERFACES.md` §6 초안에는 `attempt`(재시도 회차)가 인자로 있었다. 제외했다.

재시도는 "같은 질문을 다시 하는 것"이다. 열쇠에 회차가 들어가면 재시도마다 열쇠가
달라져 **캐시가 사실상 동작하지 않는다.** 캐시를 일부러 우회해야 하는 상황은
`cache_mode`(`off` / `refresh`)로 다룬다 — 열쇠의 일이 아니다.

### 기본값 파라미터는 열쇠에서 제외한다

`params.model_dump(exclude_defaults=True)`를 쓴다. `GenParams`에 신규 필드가
**기본값을 갖고** 추가되어도 기존 열쇠가 유지된다. core의 append-only 규칙과 캐시
호환성을 동시에 지키는 방법이다.

### 이미지 순서는 유지한다

`media_sha`는 정렬하지 않는다. 이미지 순서가 바뀌면 다른 질문이기 때문이다.

**되돌리는 비용**: 열쇠 규칙을 바꾸면 기존 캐시가 전부 무효가 된다. 변경이 필요하면
`cache_key`를 고치지 말고 `cache_key_v2`를 추가한다. 형식 버전 `ck1`이 열쇠 안에 들어 있다.

---

## D3~D7 · 방향은 정해졌고 적용 시점만 남은 것

| # | 결정 | 적용 |
|---|------|------|
| D3 | 비결정성 — **전제가 깨졌다. 아래 M1 발견 참조** | 재검토 필요 |
| D4 | 골든셋 버전 — `dataset_version` 필수. 다르면 베이스라인 비교를 거부(`ContractViolation`) | M5 |
| D5 | 저장 포맷 — JSONL(원본) + Parquet(집계). SQLite는 인덱스 전용 | M2 |
| D6 | 시크릿 — API 키는 환경변수만. manifest에는 앞 4자리 지문만 | M1 |
| D7 | async/sync 양면 — `providers`·`runner`에 sync 래퍼 제공(채택률이 걸려 있다) | M1 |

`Dataset.version`은 M0에서 이미 필수 필드로 강제된다(테스트 있음).

---

## M0에서 구현하며 생긴 결정

설계 문서에 없던 것들이다. 전부 되돌리기 싸지만, 왜 그랬는지는 남긴다.

### `GateResult`·`GateViolation`을 `core/types.py`에 추가

`INTERFACES.md` §3의 `Gate` 프로토콜이 `-> "GateResult"`를 참조하는데 정의가 없었다.
프로토콜이 import 되려면 실체가 필요하다. 최소 형태로 넣었다 — `passed`, `violations[]`,
`newly_failing[]`, `newly_passing[]`, 그리고 `exit_code` 프로퍼티.
**M5에서 게이트를 실제로 만들 때 이 형태를 다시 검토할 것.**

### `TimeoutError`가 내장 `TimeoutError`도 상속한다

`class TimeoutError(TransientError, builtins.TimeoutError)`.
문서가 이름을 그렇게 정했는데, 내장 예외를 가리면 `except TimeoutError`로 잡던 기존 코드가
우리 예외를 놓친다. 둘 다 상속해 그 함정을 없앴다.

### `TestCase.__test__ = False`

pytest가 `Test`로 시작하는 클래스를 테스트로 오인해 수집 경고를 낸다. 이 타입을 import 하는
**모든 하위 프로젝트**에서 같은 경고가 나므로 core에서 한 번에 막았다.

### 경계 계약을 `.importlinter`가 아니라 `pyproject.toml`에 둔다

`.importlinter`(ini)는 시스템 로케일로 읽혀 **한글 주석이 cp949 환경에서 깨진다**(실제로 겪음).
TOML은 항상 UTF-8이다. 계약 이름에는 ASCII 구두점만 쓴다 — cp949 콘솔이 `—`나 `·`를
출력하지 못해 도구가 죽는다.

### 워크스페이스 루트는 배포되지 않는다 (`[tool.uv] package = false`)

배포 단위는 `packages/` 아래 5개뿐이다. 루트는 개발 편의를 위한 껍데기다.

### `core[testing]`은 의존이 없는 빈 extra다

페이크는 추가 런타임 의존이 없고 pytest도 필요 없다. 그래도 extra를 선언한 이유는
설치 의도를 이름으로 남기고, 나중에 픽스처 빌더가 무거워져도 호출부를 바꾸지 않기 위해서다.


---

## M1에서 발견한 것 — D3의 전제가 깨졌다

### `temperature=0`을 쓸 수 없는 모델이 있다

설계 문서 전체가 "QA/게이트는 `temperature=0`으로 흔들림을 최소화한다"를 전제한다.
**최신 모델에서는 그 파라미터가 아예 제거되었다.**

| 모델 | `temperature`·`top_p` |
|---|---|
| Fable 5 · Opus 5 · Opus 4.8 · Opus 4.7 · Sonnet 5 | **제거됨 — 보내면 400** |
| Opus 4.6 · Sonnet 4.6 · Haiku 4.5 | 받는다 |

`GenParams.temperature`의 기본값이 `0.0`이므로, 아무 생각 없이 보내면 **최신 모델에서는
모든 호출이 실패한다.** 어댑터가 이걸 알고 빼서 보낸다(`SAMPLING_REMOVED`).
무엇을 뺐는지는 `provider_meta.dropped_params`에 남긴다 — 조용히 버리면 재현이 불가능해진다.

**결정이 필요한 것**: 그러면 게이트 실행의 재현성은 무엇으로 확보하는가.
현재 코드는 "빼고 보낸다"까지만 하고, 재현성 전략은 열어 두었다. 선택지는 셋이다.

1. **게이트용 모델을 sampling 지원 모델로 고정** — `temperature=0`을 계속 쓴다. 대신 평가 대상이
   제품에서 쓰는 모델과 달라질 수 있다.
2. **반복 측정으로 대체** — 게이트도 n=3으로 돌려 평균과 표준편차를 보고, 임계값을
   "평균 − 2σ"로 잡는다. 비용이 3배가 된다.
3. **흔들림을 지표로 인정** — 게이트를 단일 실행이 아니라 신뢰구간 겹침으로 판정한다.

M5(게이트) 전에 정하면 된다. 지금 막을 필요는 없다.

### `seed`도 없다

Anthropic API에는 `seed` 파라미터가 없다. `GenParams.seed`는 다른 프로바이더(vLLM 등)를 위한
자리이고, Anthropic 어댑터에서는 `dropped_params`에 기록만 한다.

### 예외 클래스가 자기 상태 코드를 안다

`RateLimitError` → 429, `TimeoutError` → 408, `AuthError` → 401을 기본값으로 갖는다.

PLAN §4의 스니펫이 재시도 정책을 HTTP 코드로 적는다(`retry_on=(429, 500, 502, 503, 504)`).
상태 코드가 비어 있으면 그 정책이 우리 예외를 **놓친다** — 실제로 예제를 돌리다 걸렸다.
클래스 자체가 그 상황이므로 기본값을 갖는 편이 맞다.

### 단가를 모르는 모델은 아는 척하지 않는다

`MODEL_PRICING`에 없는 모델은 `Pricing.unknown()`이 되어 **비용이 0으로 계산된다.**
0이면 예산 상한이 동작하지 않으므로, 생성 시 경고를 남기고 `provider_meta.pricing="unknown"`을
응답에 박는다. 짐작한 단가로 조용히 계산하는 것보다 "모른다"가 안전하다.

Sonnet 5의 도입가($2/$10, 2026-08-31까지)는 반영하지 않고 정가($3/$15)로 계산한다 —
예산 상한은 과소 추정보다 과대 추정이 안전하다.

### SDK의 재시도를 끈다

`AsyncAnthropic(max_retries=0)`으로 만든다. SDK 기본값은 2회다.
두 겹으로 재시도하면 **실제 호출 수가 설정의 곱**이 되어 비용 예측과 `attempt` 기록이 전부 깨진다.
재시도·백오프·예산은 `runner` 한 곳에서만 한다.

### 예산을 넘긴 응답도 버리지 않는다

한도를 넘기는 순간 예외를 던지면 **이미 돈을 낸 그 응답이 사라진다.**
엔진은 그 응답까지 내보낸 뒤 새 요청을 멈추고, 진행 중인 것을 거둔 다음 `BudgetExceeded`를 던진다.

### 파싱 결과는 dict로 정규화한다

`JsonParser(schema=...)`가 pydantic 모델로 검증하더라도 `ParsedOutput.value`에는
`model_dump(mode="json")`을 담는다. 모델 인스턴스를 그대로 두면 `CaseRecord`를 JSONL로
저장할 때 걸린다.

### cp949 함정 — 세 번째

이번엔 예제 출력이었다(`—`를 print 하면 한국어 Windows 콘솔에서 `UnicodeEncodeError`).
지금까지 세 곳에서 같은 문제가 났다: import-linter 설정 파일, import-linter 출력, 예제 출력.

**규칙**: 화면에 출력되는 문자열에는 `—`(em dash)를 쓰지 않는다. 문서와 docstring은 무관하다.
예제는 `sys.stdout.reconfigure(errors="replace")`로 한 번 더 막아 두었다.
