"""mproc.providers — 모델 호출 어댑터.

`generate(ModelRequest) -> ModelResponse`. 창구가 무엇이든 나오는 데이터는 같다.
그래서 설정 한 줄로 갈아끼운다.

| 종류 | 무엇을 부르나 | 언제 쓰나 |
|---|---|---|
| `cloud` | Anthropic / OpenAI / Google API | 상용 모델 성능을 볼 때 |
| `selfhosted` | 우리 서버의 vLLM, Ollama | 오픈 모델을 직접 돌릴 때 (M3) |
| `service` | 우리 서비스의 API | 모델이 아니라 제품 전체를 테스트할 때 (M3) |

**이미지 처리 경계**: 이 패키지는 `mproc.media`를 import 하지 않는다.
`core.MediaPayload`(mime + bytes)를 받을 뿐이고, 그것을 만드는 일은 `media`가 한다.

어댑터는 무거운 SDK를 필요할 때만 불러온다. `import mproc.providers`만으로는
`anthropic`이 설치되어 있지 않아도 된다.
"""

from mproc.providers.base import BaseProvider, Pricing, RawResult, translate_exception

__version__ = "0.1.0.dev0"

__all__ = ["__version__", "BaseProvider", "Pricing", "RawResult", "translate_exception"]
