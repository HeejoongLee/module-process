# ModeulProcess

LLM/VLM 평가·테스트 모듈. **1차 목표는 평가 하니스가 아니라, 각 모듈을 떼어내 다른
프로젝트에 그대로 붙일 수 있게 만드는 것**이다. 평가 파이프라인은 그 모듈들이 정상
동작함을 증명하는 첫 번째 소비자다.

```
packages/
├─ mproc-core/        계약 · 프로토콜 · 페이크        의존: pydantic 뿐
├─ mproc-providers/   cloud / selfhosted / service   의존: core (+ SDK는 extras)
├─ mproc-runner/      동시성 · 재시도 · 캐시 · 재개   의존: core
├─ mproc-toolkit/     media · prompts · parsers       의존: core
└─ mproc-eval/        datasets · scorers · storage
                      gates · reporting · cli         의존: core (+ runner)
```

## 개발

```bash
uv sync                # 5개 패키지 + 개발 도구 설치
uv run pytest          # 테스트
uv run lint-imports    # 부품 경계 계약 검사
uv run ruff check .    # 린트
```

경계 계약은 `pyproject.toml`의 `[tool.importlinter]`에 있다. 사람 규율이 아니라 CI가 강제한다.

## 문서

| 문서 | 답하는 질문 |
|---|---|
| [docs/START_HERE.md](docs/START_HERE.md) | 무슨 작업을 하나? (처음이면 여기부터) |
| [docs/process-map.html](docs/process-map.html) | 어느 부품이 어느 공정에 끼나? (브라우저로 연다) |
| [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) | 다 만들면 무슨 일이 벌어지나? |
| [docs/PLAN.md](docs/PLAN.md) | 어떻게 만들 것인가? |
| [docs/INTERFACES.md](docs/INTERFACES.md) | 부품끼리 정확히 뭘 주고받나? |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 되돌릴 수 없는 결정과 그 근거 |

## 진행

- **M0 워크스페이스 — 완료.** 5개 패키지 골격, `core` 계약, 경계 계약 3개, CI
- **M1 단독 사용 증명 — 완료.** Anthropic 어댑터 · 실행 엔진 · JSON 파서.
  세 부품이 각각 자기 패키지 하나만 설치한 환경에서 돈다 ([examples/](examples/))
- **M2 첫 소비자 — 완료.** datasets · prompts · storage · 규칙 채점자 · `mproc run`.
  10건이 처음부터 끝까지 흐르고, 중단해도 이어할 수 있다
- **M3 어댑터 확장 — 완료.** media(리사이즈·지문·캐시) · selfhosted(vLLM/TGI/LM Studio/Ollama)
  · service(우리 서비스 블랙박스). 설정의 provider 블록만 바꿔 3종을 갈아끼운다
- **M4 채점 확대 — 완료.** 파서 3종 · 채점자 15종 · 집계.
  지표에 신뢰구간이 붙고 태그로 쪼개진다
- **M5 리포팅·게이트 — 다음.** 실행 간 diff · 베이스라인 · 회귀 판정 · CI exit code

## 30초 만에 돌려보기

```bash
uv sync
uv run mproc run configs/receipt_smoke.yaml
```

API 키가 필요 없다. 설정의 페이크 프로바이더가 정규식으로 답을 만들어
공정 1→7이 이어져 있는지 확인한다. 실제 모델로 바꾸려면 설정에서 프로바이더 두 줄만 고친다.
