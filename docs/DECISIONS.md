# 결정 기록

> 되돌리기 어려운 결정과 그 근거 · 마지막 갱신 2026-08-22 (M0)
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
| D3 | 비결정성 — QA/게이트는 `temperature=0`·n=1, 벤치마크는 n=3 후 평균 ± 표준편차 | M2 · M6 |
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
