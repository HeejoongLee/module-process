# 예제 — 각 부품이 혼자 도는지 확인하는 곳

이 프로젝트의 1순위 목표는 평가 하니스가 아니라 **각 부품을 떼어내 다른 프로젝트에
그대로 붙일 수 있게 만드는 것**이다. 이 세 파일이 그 목표의 시험지다.

각 예제는 **자기 패키지 하나만 설치한 환경에서** 돌아야 한다. CI가 매번 확인한다
(`.github/workflows/ci.yml`의 "떼어내도 도는가" 잡).

| 예제 | 필요한 것 | 보여주는 것 |
|---|---|---|
| `01_providers_alone.py` | `mproc-providers` | 비용·지연 계측이 붙은 통합 LLM/VLM 클라이언트 |
| `02_runner_alone.py` | `mproc-runner` | 동시성 · 재시도 · 캐시 · 재개 · 예산 |
| `03_parsers_alone.py` | `mproc-toolkit` | 지저분한 응답에서 JSON 꺼내기 |
| `04_provider_swap.py` | 워크스페이스 전체 | **프로바이더 3종 교체** — 설정에서 provider 블록만 바꾼다 |

`04`는 앞의 셋과 성격이 다르다. 앞의 셋이 "부품이 혼자 도는가"를 보인다면,
`04`는 "조립한 뒤에도 부품을 갈아끼울 수 있는가"를 보인다. vLLM도 우리 서비스도 없는
환경에서 돌리려고 로컬에 스텁 서버를 띄운다 — 실제 HTTP를 말하는 서버다.

## 워크스페이스에서 전부 실행

```bash
uv run python examples/01_providers_alone.py
uv run python examples/02_runner_alone.py
uv run python examples/03_parsers_alone.py
```

## 격리 환경에서 하나만 (경계가 살아 있는지 확인)

```bash
uv venv .venv-iso
uv pip install --python .venv-iso ./packages/mproc-runner
.venv-iso/bin/python examples/02_runner_alone.py     # Windows: .venv-iso/Scripts/python.exe
```

`mproc-providers`가 설치되어 있지 않아도 `02`가 도는 것이 핵심이다.
프로바이더는 주입받기 때문에, runner는 그런 패키지가 있는지도 모른다.

## 진짜 모델을 부르려면

`01`은 `ANTHROPIC_API_KEY`가 있으면 실제로 호출하고, 없으면 스텁 클라이언트로 같은 경로를 돈다.

```bash
uv pip install "mproc-providers[anthropic]"
export ANTHROPIC_API_KEY=sk-ant-...
uv run python examples/01_providers_alone.py
```

스텁을 꽂을 수 있다는 것 자체가 어댑터가 SDK에 얽혀 있지 않다는 증거다.
테스트도 같은 문으로 들어간다 — `packages/mproc-providers/tests/`는 SDK 없이 전부 통과한다.
