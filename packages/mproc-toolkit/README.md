# mproc-toolkit

세 부품이 한 배포에 들어 있다. 경계는 서로 지킨다 — 셋은 서로를 import 하지 않는다.

| 모듈 | 단독 용도 |
|---|---|
| `mproc.parsers` | LLM 출력에서 JSON/코드 안전하게 뽑기 |
| `mproc.media` | VLM 이미지 전처리 · 해상도 상한 · sha256 캐시 |
| `mproc.prompts` | 프롬프트 파일 버전 관리 |

> 상태: M0에서 골격만. parsers는 M1, media는 M3, prompts는 M2.
