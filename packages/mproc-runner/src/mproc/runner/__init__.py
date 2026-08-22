"""mproc.runner — 배치 실행 엔진.

동시성 · 재시도 · 레이트리밋 · 캐시 · 체크포인트/재개 · 예산 상한.
평가와 무관한 대량 생성 작업에도 그대로 쓴다.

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

`mproc.providers`를 import 하지 않는다. 프로바이더는 주입받는다.
"""

from mproc.runner.budget import Budget
from mproc.runner.cache import Cache, CacheMode, DiskCache, MemoryCache
from mproc.runner.checkpoint import Checkpoint, JsonlCheckpoint, MemoryCheckpoint
from mproc.runner.engine import Engine, RunStats
from mproc.runner.ratelimit import RateLimiter
from mproc.runner.retry import RetryPolicy

__version__ = "0.1.0.dev0"

__all__ = [
    "__version__",
    "Engine",
    "RunStats",
    "RetryPolicy",
    "Budget",
    "Cache",
    "CacheMode",
    "MemoryCache",
    "DiskCache",
    "Checkpoint",
    "JsonlCheckpoint",
    "MemoryCheckpoint",
    "RateLimiter",
]
