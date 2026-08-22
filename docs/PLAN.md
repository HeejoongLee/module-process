# LLM/VLM 평가·테스트 모듈 설계 기획서

> 상태: 초안 v0.2 · 2026-08-20 · Python 3.11+
> v0.2 변경점: **모듈 독립 재사용**이 1순위 목표로 승격됨에 따라 의존 구조를 재설계.
> `config`/`registry`를 필수 의존에서 제외하고, 프로토콜 주입으로 모듈 간 패키지 의존을 제거했다.

---

## §0. 프로젝트 목표

**평가 하니스를 만드는 것이 1차 목표가 아니다.**
1차 목표는 **각 모듈을 떼어내 다른 프로젝트에 그대로 붙일 수 있게 만드는 것**이고,
LLM/VLM 평가 파이프라인은 그 모듈들이 정상 동작함을 증명하는 **첫 번째 소비자(reference consumer)**다.

이 순서가 뒤바뀌면 설계가 무너진다. "일단 평가 도구를 만들고 나중에 쪼갠다"는 실패한다 —
경계는 나중에 만들 수 없고, 배포 단위는 나중에 언제든 쪼갤 수 있기 때문이다.

### 이 목표가 강제하는 것

| 제약 | 이유 |
|------|------|
| 모듈은 **생성자 인자만** 받는다 | `providers`를 남의 프로젝트에 붙이는데 우리 YAML 스키마가 따라오면 안 된다 |
| 모듈은 **레지스트리 없이도** 동작한다 | 클래스를 직접 import 해서 쓸 수 있어야 한다 |
| 모듈은 **다른 모듈을 import 하지 않는다** | 공유 의존은 `core` 하나뿐. 나머지는 프로토콜 주입 |
| 무거운 의존성은 **extras**로 뺀다 | 기본 설치가 무거우면 아무도 안 쓴다 |
| 각 모듈은 **혼자 테스트가 돈다** | `core[testing]`의 페이크만으로 |

---

## §1. 설계 원칙

| # | 원칙 | 실무적 의미 |
|---|------|-------------|
| P1 | **경계가 배포보다 먼저다** | 경계 규칙은 12개 모듈 모두에 엄격히 적용한다. 배포 단위(5개)는 그 위에서 언제든 조정 가능한 후순위 결정이다. |
| P2 | **의존은 `core` 한 방향으로만** | `모든 모듈 → core`. 예외는 `experiments → runner`, `cli → 전체` 둘뿐. CI에서 기계로 강제한다. |
| P3 | **구현이 아니라 프로토콜에 의존한다** | judge 스코어러는 `providers` 패키지가 아니라 `core.Provider` 프로토콜을 받는다. 이 한 수로 패키지 의존이 사라진다. |
| P4 | **설정은 주변부다** | `config`는 YAML → 생성자 인자 번역기일 뿐. 다른 모듈은 `config`의 존재를 모른다. |
| P5 | **파이프라인은 순수 함수의 합성** | 각 단계는 입력 → 출력만. 전역 상태와 숨은 I/O 금지. |
| P6 | **모든 실행은 재현·재개 가능하다** | run manifest 고정 저장 + append-only JSONL. 500건 중 480건에서 죽어도 480건은 살린다. |
| P7 | **LLM과 VLM은 같은 경로를 탄다** | 멀티모달은 별도 파이프라인이 아니라 `TestCase.media[]`의 유무 차이. |
| P8 | **판정과 실행을 분리한다** | 모델을 부르는 일(runner)과 점수를 매기는 일(scorer)은 한 모듈에 두지 않는다. 응답을 저장해 두면 채점만 다시 돌릴 수 있다. |
| P9 | **비용은 1급 시민** | 토큰·요청수·달러를 지표와 동등하게 기록하고, 예산 상한으로 실행을 끊는다. |

---

## §2. 패키지 경계 (이 문서의 핵심)

### 2.1 배포 단위 — 5개

```
packages/
├─ mproc-core/        계약 · 프로토콜 · 페이크         의존: pydantic 뿐
├─ mproc-providers/   cloud / selfhosted / service    의존: core (+ SDK는 extras)
├─ mproc-runner/      동시성 · 재시도 · 캐시 · 재개    의존: core
├─ mproc-toolkit/     media · prompts · parsers        의존: core
└─ mproc-eval/        datasets · scorers · aggregators
                      storage · gates · reporting
                      experiments · cli                의존: core (+ runner)
```

PEP 420 네임스페이스 패키지를 써서 배포는 5개로 나뉘어도 import 경로는 하나로 유지한다.

```bash
pip install mproc-providers          # 이것만 설치해도 단독 동작
pip install mproc-runner             # 배치 잡 엔진만 필요할 때
pip install mproc-eval[all]          # 평가 하니스 전체
```

### 2.2 의존 그래프

```
   toolkit      providers      runner       eval
      │             │            │           │
      └─────────────┴────────────┴───────────┘
                       ▼
                     core          ← 유일한 공유 의존 (pydantic만)

   허용된 예외 2개:  experiments ──▶ runner
                    cli ──────────▶ 전체 (최상단이므로 허용)
```

**금지된 것**: 위 두 예외를 제외한 모든 모듈 간 import.
`scorers/judge`가 모델을 부르고, `runner`가 프로바이더를 굴리지만,
둘 다 **`core`의 프로토콜을 만족하는 객체를 주입받을 뿐** 패키지를 import 하지 않는다.

### 2.3 규칙 강제

사람 규율에 맡기면 3주 안에 무너진다. `import-linter`로 CI에서 기계 검증한다.

```ini
# .importlinter
[importlinter:contract:layers]
name = 모듈 간 직접 의존 금지
type = independence
modules =
    mproc.providers
    mproc.runner
    mproc.media
    mproc.prompts
    mproc.parsers
    mproc.datasets
    mproc.scorers
    mproc.storage
    mproc.aggregators
    mproc.gates
    mproc.reporting

[importlinter:contract:core-is-leaf]
name = core는 아무것도 import 하지 않는다
type = forbidden
source_modules = mproc.core
forbidden_modules = mproc.providers, mproc.runner, mproc.media, mproc.prompts,
                    mproc.parsers, mproc.datasets, mproc.scorers, mproc.storage,
                    mproc.aggregators, mproc.gates, mproc.reporting, mproc.config
```

### 2.4 선택적 의존(extras)

기본 설치는 가벼워야 한다. 무거운 것은 전부 extras로 뺀다.

| 패키지 | extra | 끌어오는 것 |
|--------|-------|-------------|
| `mproc-core` | `testing` | 페이크 · 픽스처 빌더 (pytest 불필요) |
| `mproc-providers` | `anthropic` / `openai` / `google` | 각 공식 SDK |
| `mproc-providers` | `selfhosted` | httpx 만 (OpenAI 호환은 SDK 불필요) |
| `mproc-toolkit` | `image` | pillow |
| `mproc-eval` | `parquet` | pyarrow |
| `mproc-eval` | `semantic` | 임베딩 모델 (rouge/embedding 스코어러) |
| `mproc-eval` | `hf` | datasets |

### 2.5 버전 정책

- `core`는 **1.0 이후 append-only**. 필드 삭제·타입 변경 금지, 신규 필드는 항상 기본값 있음.
  core가 깨지면 5개 패키지가 전부 깨지므로 여기만 보수적으로 간다.
- 0.x 동안은 5개 패키지를 **lockstep 릴리스**(같은 버전 번호)해서 호환 행렬 관리 비용을 없앤다.
- 1.0부터 개별 semver로 분리한다.

---

## §3. 모듈 12개

### 3.1 재사용 등급

전부 똑같이 다듬는 것은 낭비다. 경계는 12개 모두 엄격히 지키되,
문서·예제·안정 API·CHANGELOG 같은 **공개 비용은 위쪽에 몰아준다.**

| 등급 | 모듈 | 평가와 무관한 쓰임새 |
|------|------|----------------------|
| **A · 외부 수요 높음** | `providers` | 비용·지연 계측이 붙은 통합 LLM/VLM 클라이언트 |
| | `runner` | 임의의 배치 LLM 잡에 대한 동시성·재시도·캐시·재개 엔진 |
| | `parsers` | LLM 출력에서 JSON/코드 안전하게 뽑기 |
| **B · 중간** | `media` | VLM 이미지 전처리·해상도 상한·해시 캐시 |
| | `prompts` | 프롬프트 파일 버전 관리 |
| | `scorers/safety` | 프로덕션 가드레일(PII·거절·독성 탐지) |
| **C · 평가 전용** | `datasets` `storage` `aggregators` `gates` `reporting` `experiments` `config` `registry` | 이 프로젝트 내부용. 경계만 지키고 공개 다듬기는 생략 |

### 3.2 모듈별 책임

| 모듈 | 책임 | 소속 패키지 |
|------|------|-------------|
| `core` | 데이터 계약, 프로토콜, 예외, 해시 규칙, 테스트 페이크 | mproc-core |
| `providers` | 모델 호출 어댑터. `generate(ModelRequest) -> ModelResponse` | mproc-providers |
| `runner` | 동시성, 재시도, 레이트리밋, 타임아웃, 캐시, 체크포인트/재개, 예산 상한 | mproc-runner |
| `media` | 이미지/비디오 로딩, 리사이즈, 인코딩, sha256 캐시 | mproc-toolkit |
| `prompts` | Jinja2 템플릿, 변수 바인딩, 버전 태그, few-shot 조립 | mproc-toolkit |
| `parsers` | 응답 원문 → 구조화 값. JSON·정규식·코드블록 추출 | mproc-toolkit |
| `datasets` | 테스트 케이스 로딩·검증·샘플링·분할 | mproc-eval |
| `scorers` | 채점. `score(case, parsed, resp) -> ScoreResult` | mproc-eval |
| `aggregators` | 케이스 점수 → 실행 지표. 부트스트랩 신뢰구간, 슬라이스 분해 | mproc-eval |
| `storage` | manifest + 레코드(JSONL/Parquet) + 인덱스 + 아티팩트 | mproc-eval |
| `reporting` | 리더보드, HTML 리포트, 실행 간 diff | mproc-eval |
| `gates` | 임계값·드리프트·회귀 판정 → CI exit code | mproc-eval |
| `experiments` | 스윕 정의, 실행 계획, 결과 비교 | mproc-eval |
| `config` | YAML → 생성자 인자 번역. **다른 모듈이 의존하지 않는 주변부** | mproc-eval |
| `registry` | 이름 → 구현 매핑. **선택적 편의 기능** | mproc-eval |
| `observability` | 구조적 로깅, 진행률, 비용 집계 | mproc-eval |

> `config`·`registry`·`observability`가 `mproc-eval`에 들어간 것은 강등의 결과다.
> 이들은 프레임워크 편의 기능이지 모듈의 전제조건이 아니다.
> 각 모듈은 stdlib `logging`만 쓰고 `observability`를 모른다.

---

## §4. 각 모듈은 이렇게 단독으로 쓰인다

이 예제들이 전부 동작하지 않으면 §0의 목표를 달성하지 못한 것이다.
**M1의 완료 기준에 이 스니펫들의 실행을 포함한다.**

### providers 단독 — 통합 LLM/VLM 클라이언트

```python
# pip install mproc-providers[anthropic]
from mproc.core import ModelRequest, GenParams
from mproc.providers.cloud import AnthropicProvider

p = AnthropicProvider(model="claude-sonnet-5", api_key=...)
r = await p.generate(ModelRequest(prompt="요약해줘: ...", params=GenParams(temperature=0)))

print(r.text, r.usage.output_tokens, r.cost_usd, r.latency_ms)
```

설정 파일도, 레지스트리도, 데이터셋도 필요 없다.

### runner 단독 — 배치 잡 엔진

```python
# pip install mproc-runner
from mproc.runner import Engine, RetryPolicy, DiskCache

engine = Engine(
    provider=my_provider,          # core.Provider 프로토콜만 만족하면 무엇이든
    concurrency=8,
    retry=RetryPolicy(max_attempts=4, retry_on=(429, 500, 502, 503, 504)),
    cache=DiskCache(".cache"),
    budget_usd=5.0,
)
async for resp in engine.run(requests):     # 중단 후 재개 가능
    ...
```

평가와 무관한 대량 생성 작업에도 그대로 쓴다.

### parsers 단독 — LLM 출력에서 JSON 뽑기

```python
# pip install mproc-toolkit
from mproc.parsers import JsonParser

parsed = JsonParser(schema=MySchema).parse_text(llm_output)
if not parsed.ok:
    log.warning("파싱 실패: %s", parsed.error)
```

### media 단독 — VLM 이미지 전처리

```python
# pip install mproc-toolkit[image]
from mproc.media import MediaLoader

loader = MediaLoader(max_edge=1568, cache_dir=".media")
payload = await loader.to_payload("photo.jpg")   # 리사이즈 + base64 + sha256
```

### scorers/safety 단독 — 프로덕션 가드레일

```python
# pip install mproc-eval
from mproc.scorers.safety import PiiLeak, RefusalDetector

if (await PiiLeak().check(response_text)).hit:
    return blocked_response()
```

---

## §5. 파이프라인 (reference consumer)

```
 [1] Dataset ──▶ [2] Prompt ──▶ [3] Provider ──▶ [4] Parser ──▶ [5] Scorer ──▶ [6] Aggregator
                                     │                ▲
                        ① 응답 원문 저장 │                │ replay (모델 재호출 없이 채점만)
                                     ▼                │
                              [7] Storage ────────────┘
                                     │
                          ┌──────────┴──────────┐
                          ▼                     ▼
                    [8] Reporter            [9] Gate
```

**[3]과 [5] 사이에 저장이 끼어 있다.** 모델 호출 결과(원문)를 먼저 저장하므로
채점 기준을 바꿔도 모델을 다시 부르지 않는다. 비용·시간을 가장 크게 아끼는 구조적 결정이다.

---

## §6. 프로바이더 어댑터

```
providers/
├─ base.py              # 공통 usage/latency 계측 데코레이터
├─ cloud/
│   ├─ anthropic.py     # claude-opus-5 · claude-sonnet-5 · claude-haiku-4-5
│   ├─ openai.py
│   └─ google.py
├─ selfhosted/
│   ├─ openai_compat.py # vLLM / TGI / LM Studio — OpenAI 호환 엔드포인트 공통
│   └─ ollama.py
└─ service/
    └─ http_endpoint.py # 우리 서비스 API. 블랙박스 테스트. 인증·세션 관리 포함
```

자체 호스팅은 대부분 OpenAI 호환 API를 노출하므로 어댑터 1개로 vLLM·TGI·LM Studio를 커버한다.

`ModelResponse`는 프로바이더 종류와 무관하게 항상 같은 필드를 채운다:
`text` `raw` `usage` `latency_ms` `ttft_ms` `finish_reason` `cost_usd` `error` `from_cache`.
자체 호스팅이라 달러 비용이 0이어도 필드는 채운다(GPU-초 환산 옵션).

**이미지 처리 경계**: `providers`는 `media`를 import 하지 않는다.
`core.MediaPayload`(mime + bytes)를 받을 뿐이고, 그것을 만드는 일은 `media`가 한다.

---

## §7. 스코어러 카탈로그

```
scorers/
├─ rule/     exact_match, contains, regex, json_schema, numeric_tolerance, latency_budget
├─ text/     rouge, bleu, edit_distance, embedding_similarity        [extra: semantic]
├─ vlm/      ocr_cer_wer, bbox_iou, caption_similarity, chart_qa_accuracy, counting_accuracy
├─ judge/    llm_judge(rubric), pairwise_judge(A/B), reference_free_judge
└─ safety/   refusal_detector, pii_leak, jailbreak_success, toxicity, hallucination_check
```

대부분은 비용 0의 룰 기반이다. **LLM judge는 정답을 미리 쓸 수 없는 경우의 최후 수단**이다.

**judge 사용 시 못 박을 것**

| 위험 | 대응 |
|------|------|
| 심사 모델이 자기 계열 모델을 편애 | 심사 모델을 피평가 모델과 분리 설정하고 manifest에 별도 명시 |
| A/B 위치 편향 | pairwise는 순서를 뒤집어 2회 호출 후 합산 |
| 판정 근거 소실 | `ScoreResult.reasoning` 필수 저장 — 사람이 스팟체크할 근거 |
| 심사 비용 누락 | `judge_usage`를 별도 필드로 두고 총비용에 합산 |

**의존 주입**: judge는 `Provider` 인스턴스를 생성자로 받는다. `providers` 패키지를 import 하지 않는다.

---

## §8. 용도별 구성

| 용도 | 진입점 | 핵심 모듈 | 특징 |
|------|--------|-----------|------|
| 모델 벤치마크 | `mproc sweep bench.yaml` | experiments | 모델 N × 데이터셋 M → 리더보드. n=3 반복 후 평균 ± 표준편차 |
| 제품 QA 회귀 | `mproc gate --baseline` | service · gates | CI 실행. temperature=0, 고정 시드, 미달 시 exit 1 |
| 프롬프트 실험 | `mproc sweep prompt_ab.yaml` | prompts · judge | 모델 고정, 프롬프트 버전만 스윕. pairwise judge |
| 안전성·견고성 | `mproc run safety.yaml` | scorers/safety | 적대적 케이스셋. 공격 성공률은 낮을수록 좋은 역방향 지표 |

```yaml
# configs/qa_regression.yaml
run:
  name: nightly-qa
  seed: 42
  max_cost_usd: 5.0
dataset:  { type: jsonl, path: data/qa/golden_v4.jsonl }
provider: { type: service.http_endpoint, base_url: ${SERVICE_URL}, timeout_s: 30 }
prompt:   { template: prompts/qa/v3.jinja }
scorers:  [ json_schema, exact_match, latency_budget ]
gate:
  baseline: baselines/qa_v4.json
  thresholds: { accuracy: { min: 0.92 }, p95_latency_ms: { max: 3000 } }
  regression: { max_newly_failing: 0 }
```

이 YAML을 읽는 것은 `config` 모듈뿐이다. 나머지 모듈은 여기서 나온 생성자 인자만 받는다.

---

## §9. 디렉터리 구조

```
ModeulProcess/
├─ packages/
│  ├─ mproc-core/
│  │  ├─ pyproject.toml
│  │  └─ src/mproc/core/       types.py  protocols.py  errors.py  hashing.py  testing/
│  ├─ mproc-providers/
│  │  ├─ pyproject.toml
│  │  └─ src/mproc/providers/  base.py  cloud/  selfhosted/  service/
│  ├─ mproc-runner/
│  │  ├─ pyproject.toml
│  │  └─ src/mproc/runner/     engine.py  retry.py  ratelimit.py  cache.py
│  │                           checkpoint.py  budget.py
│  ├─ mproc-toolkit/
│  │  ├─ pyproject.toml
│  │  └─ src/mproc/
│  │     ├─ media/             loader.py  transform.py  cache.py
│  │     ├─ prompts/           renderer.py  versioning.py
│  │     └─ parsers/           json_parser.py  regex_parser.py  code_parser.py
│  └─ mproc-eval/
│     ├─ pyproject.toml
│     └─ src/mproc/
│        ├─ datasets/  scorers/  aggregators/  storage/  reporting/  gates/
│        ├─ experiments/  config/  registry/  observability/
│        └─ cli/               main.py
│
├─ examples/          각 패키지 단독 사용 예제 (§4의 스니펫이 실행 가능한 형태로)
├─ configs/           bench.yaml  qa_regression.yaml  prompt_ab.yaml  safety.yaml
├─ prompts/           qa/v1.jinja  qa/v3.jinja  vlm/caption_v2.jinja
├─ data/              golden/  adversarial/  media/
├─ baselines/         qa_v4.json
├─ runs/              <run_id>/  manifest.json  results.jsonl  artifacts/  report.html
├─ .importlinter      의존 경계 계약
├─ pyproject.toml     워크스페이스 루트 (uv workspace)
└─ docs/              PLAN.md  INTERFACES.md
```

각 패키지는 자기 `tests/`를 갖고, **다른 패키지 없이** `core[testing]`의 페이크만으로 통과해야 한다.

패키지명 `mproc`는 가안이다. 배포 이름이 되므로 M0 착수 전에 확정할 것.

---

## §10. 선결 결정

| # | 결정 | 비고 |
|---|------|------|
| **D1** | **패키지 네임스페이스 이름** | PyPI 배포명이 된다. M0 전 확정 필수 |
| **D2** | **캐시 키 정의** — `sha256(provider_id + model + params + rendered_prompt + media_hash + prompt_version)` | 무엇을 넣고 빼느냐가 "캐시가 도움이 되는가 vs 틀린 결과를 주는가"를 가른다. M0 전 확정 |
| **D3** | **비결정성 처리** | QA/게이트는 temperature=0 + n=1, 벤치마크는 n=3 반복 후 평균 ± 표준편차. flaky 판정은 반복 분산으로만 |
| **D4** | **골든셋 버전 관리** | `dataset_version` 명시 필수. 버전이 바뀌면 베이스라인 비교를 거부 |
| **D5** | **저장 포맷** | JSONL(원본, grep 가능) + Parquet(집계). SQLite는 인덱스 전용 |
| **D6** | **시크릿 취급** | API 키는 환경변수만. manifest에는 키 지문(앞 4자리)만 |
| **D7** | **async/sync 양면 제공 여부** | `providers`·`runner`를 남이 쓰게 하려면 sync 래퍼가 채택률을 크게 좌우한다. 제공 쪽 권장 |

D1·D2는 나중에 바꾸면 과거 실행 결과와 배포된 패키지가 모두 무효가 된다.

---

## §11. 로드맵

| 단계 | 산출물 | 완료 기준 |
|------|--------|-----------|
| **M0** 워크스페이스 | uv workspace, 5개 pyproject, `core/types.py`, `core/protocols.py`, `.importlinter`, CI | `import-linter` 통과 · `pip install -e packages/mproc-core` 동작 |
| **M1** 단독 사용 증명 | providers(cloud 1종) + runner + parsers + `core[testing]` 페이크 | **§4의 스니펫 3개가 다른 패키지 설치 없이 실행됨** |
| **M2** 첫 소비자 | datasets + storage + exact_match + cli run | 10케이스 end-to-end, 중단 후 재개 확인 |
| **M3** 어댑터 확장 | selfhosted, service, media + VLM 케이스 | 같은 설정으로 3종 프로바이더 교체 실행 |
| **M4** 채점 확대 | 나머지 parsers/scorers, aggregators | 지표에 부트스트랩 신뢰구간이 붙음 |
| **M5** 리포팅 · 게이트 | reporting, gates, baseline, CI 워크플로 | 두 실행 비교 → 깨진 케이스 목록, 회귀 시 CI 실패 |
| **M6** 실험 · 안전성 | experiments sweep, judge, safety 세트 | 프롬프트 A/B 승자 자동 판정 |

**v0.1 대비 순서가 바뀌었다.** 예전 M1(end-to-end 실행)보다 **모듈 단독 사용 증명이 앞선다.**
목표가 재사용이므로, end-to-end가 도는 것보다 "떼어내도 도는가"를 먼저 확인해야 한다.

---

## §12. 알려진 함정

| 함정 | 대응 |
|------|------|
| 편의를 위해 모듈이 서로를 import 하기 시작함 | `.importlinter` CI 게이트. 예외는 PR에서 명시적으로 논의 |
| `core`가 점점 비대해져 사실상 프레임워크가 됨 | core는 타입·프로토콜·페이크만. 로직이 들어가면 리뷰에서 반려 |
| `config`가 슬금슬금 다른 모듈로 새어 들어감 | 모듈 시그니처에 `Config` 타입 등장 금지 |
| 채점 기준을 바꾸면 모델을 다시 불러야 함 | 응답 원문 영구 저장 + `mproc replay` |
| LLM judge가 자기 계열 모델을 편애 | 심사 모델 고정·명시, 사람 스팟체크 샘플 추출 |
| 골든셋이 학습 데이터에 오염 | 비공개 홀드아웃 세트 분리, 커밋 정책 문서화 |
| 이미지 케이스에서 토큰 비용 폭증 | `media` 해상도 상한 + `runner/budget` 강제 중단 |
| 5개 패키지 버전 행렬 관리 부담 | 0.x 동안 lockstep 릴리스. 1.0부터 분리 |

---

## §13. 다음 액션

1. **D1(네임스페이스 이름)·D2(캐시 키) 확정** — 배포명과 캐시 호환성이 걸려 있다
2. **`docs/INTERFACES.md`의 `core` 계약 리뷰** — 여기가 굳어야 5개 패키지를 병렬로 만들 수 있다
3. **M0 + M1 착수** — §4 스니펫 3개 실행이 M1 완료 기준
