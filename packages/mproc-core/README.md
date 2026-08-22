# mproc-core

5개 배포 패키지가 공유하는 **유일한** 의존. 여기 정의된 타입과 프로토콜이 모듈 간 유일한 접점이다.

- 런타임 의존은 `pydantic` 하나
- **로직을 넣지 않는다** — 타입 · 프로토콜 · 예외 · 해시 함수 · 페이크만
- 1.0 이후 **append-only** (필드 삭제·타입 변경 금지, 신규 필드는 항상 기본값)
- 다른 `mproc.*`를 import 하지 않는다 (`.importlinter`의 `core-is-leaf` 계약으로 강제)

```python
from mproc.core import ModelRequest, GenParams, cache_key
from mproc.core.testing import FakeProvider, make_case, make_response
```

명세: `docs/INTERFACES.md`
