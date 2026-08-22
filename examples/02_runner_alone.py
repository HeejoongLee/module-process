"""runner 단독 — 배치 잡 엔진.

    pip install mproc-runner
    python examples/02_runner_alone.py

평가와 무관한 대량 생성 작업에도 그대로 쓴다.
`mproc-providers`가 설치되어 있지 않아도 돈다 — 프로바이더는 주입받기 때문이다.
여기서는 core[testing]의 페이크를 주입한다. 진짜 프로바이더로 바꿔도 코드는 그대로다.
"""

import asyncio
import sys

if hasattr(sys.stdout, "reconfigure"):
    # 한국어 Windows 콘솔은 cp949다. 출력할 수 없는 글자 하나 때문에
    # 예제가 UnicodeEncodeError로 죽는 일을 막는다.
    sys.stdout.reconfigure(errors="replace")
import tempfile
from pathlib import Path

from mproc.core import ModelRequest, RateLimitError
from mproc.core.testing import FakeProvider
from mproc.runner import DiskCache, Engine, JsonlCheckpoint, RetryPolicy


def requests(n: int) -> list[ModelRequest]:
    return [ModelRequest(prompt=f"{i}번 문서를 요약해줘", case_id=f"doc_{i:03d}") for i in range(n)]


async def main() -> None:
    print("[2] runner 단독 - 동시성 · 재시도 · 캐시 · 재개 · 예산")
    workdir = Path(tempfile.mkdtemp(prefix="mproc-example-"))

    # 3번째 호출에서 한 번 429를 맞는 프로바이더.
    # 이 자리에 AnthropicProvider든 vLLM이든 들어간다 — 엔진은 무엇인지 모른다.
    provider = FakeProvider(
        responses=["요약본"],
        raises=[None, None, RateLimitError("429 Too Many Requests"), None],
        latency_ms=20,
        sleep=True,
        cost_per_call=0.002,
        output_tokens=142,
    )

    events: list[str] = []
    engine = Engine(
        provider=provider,
        concurrency=8,
        retry=RetryPolicy(max_attempts=4, retry_on=(429, 500, 502, 503, 504)),
        cache=DiskCache(workdir / "cache"),
        checkpoint=JsonlCheckpoint(workdir / "done.keys"),
        budget_usd=5.0,
        on_event=lambda name, _: events.append(name),
    )

    out = [r async for r in engine.run(requests(10))]
    s = engine.stats
    print(f"   1차 실행  {len(out)}건 · 재시도 {s.retried} · 실패 {s.failed} · ${s.cost_usd:.4f}")
    print(f"   호출 수   {provider.call_count} (10건 + 재시도 {s.retried}회)")

    # 같은 명령을 다시 — 체크포인트가 전부 건너뛴다. 4달러를 아끼는 지점.
    engine2 = Engine(provider=provider, checkpoint=JsonlCheckpoint(workdir / "done.keys"))
    again = [r async for r in engine2.run(requests(10))]
    print(f"   재개      새로 부른 것 {len(again)}건 · 건너뜀 {engine2.stats.skipped}건")

    # 체크포인트를 지우면 이번엔 캐시가 받아낸다 — 모델을 부르지 않는다.
    before = provider.call_count
    engine3 = Engine(provider=provider, cache=DiskCache(workdir / "cache"))
    cached = [r async for r in engine3.run(requests(10))]
    print(f"   캐시      {sum(r.from_cache for r in cached)}/10건이 캐시 히트 · "
          f"추가 호출 {provider.call_count - before}회")

    assert len(out) == 10 and s.failed == 0
    assert engine2.stats.skipped == 10
    assert provider.call_count == before
    print("   [ok] runner만 설치된 환경에서 동작 (providers 없이)")


if __name__ == "__main__":
    asyncio.run(main())
