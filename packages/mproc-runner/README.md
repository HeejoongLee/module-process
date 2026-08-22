# mproc-runner

임의의 배치 LLM 잡에 대한 실행 엔진. **평가와 무관한 대량 생성 작업에도 그대로 쓴다.**

```python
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

`providers`를 import 하지 않는다. 프로바이더는 생성자로 주입받는다.

> 상태: M0에서 골격만. 엔진 구현은 M1.
