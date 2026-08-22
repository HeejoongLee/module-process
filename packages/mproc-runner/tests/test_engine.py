"""엔진 — 500건을 돌릴 때 실제로 지켜야 하는 것들.

전부 core[testing]의 페이크만 쓴다. mproc-providers는 설치되어 있지 않아도 된다.
"""

import time

import pytest
from mproc.core import AuthError, BudgetExceeded, ProviderError, RateLimitError
from mproc.core.testing import FakeProvider, make_request
from mproc.runner import (
    Budget,
    CacheMode,
    DiskCache,
    Engine,
    MemoryCache,
    MemoryCheckpoint,
    RetryPolicy,
)

NO_JITTER = RetryPolicy(jitter=False, base_delay_s=0)


async def nosleep(_seconds: float) -> None:
    """테스트에서 백오프 대기를 건너뛴다."""


def reqs(n: int, prefix: str = "질문"):
    return [make_request(prompt=f"{prefix} {i}", case_id=f"c{i}") for i in range(n)]


async def collect(engine, requests):
    return [r async for r in engine.run(requests)]


# --------------------------------------------------------------------- 기본


async def test_전부_실행되고_통계가_남는다():
    p = FakeProvider(responses=["A", "B", "C"], cost_per_call=0.01, output_tokens=5)
    engine = Engine(p, concurrency=2)
    out = await collect(engine, reqs(3))

    assert len(out) == 3
    assert {r.text for r in out} == {"A", "B", "C"}
    assert engine.stats.completed == 3
    assert engine.stats.failed == 0
    assert engine.stats.cost_usd == pytest.approx(0.03)
    assert engine.stats.output_tokens == 15


async def test_모든_응답에_열쇠가_붙는다():
    """순서를 보장하지 않으므로 request_id로 맞춘다."""
    engine = Engine(FakeProvider(), concurrency=4)
    out = await collect(engine, reqs(4))
    assert all(r.request_id for r in out)
    assert len({r.request_id for r in out}) == 4


def test_sync_통로():
    out = Engine(FakeProvider(responses=["동기"])).run_sync(reqs(2))
    assert [r.text for r in out] == ["동기", "동기"]


# --------------------------------------------------------------------- 재시도


async def test_429는_기다렸다_다시_시도한다():
    p = FakeProvider(
        responses=["복구됨"], raises=[RateLimitError("429"), RateLimitError("429"), None]
    )
    engine = Engine(p, retry=NO_JITTER, sleep=nosleep)
    out = await collect(engine, reqs(1))

    assert out[0].text == "복구됨"
    assert out[0].error is None
    assert engine.stats.retried == 2
    assert p.call_count == 3


async def test_401은_재시도하지_않는다():
    """다시 걸어도 똑같이 실패한다. 4번 실패하고 4배 느려질 뿐이다."""
    p = FakeProvider(raises=[AuthError("401")])
    engine = Engine(p, retry=NO_JITTER, sleep=nosleep)
    out = await collect(engine, reqs(1))

    assert p.call_count == 1
    assert engine.stats.retried == 0
    assert "AuthError" in out[0].error


async def test_정책을_HTTP_코드로_적을_수_있다():
    """PLAN §4의 스니펫이 이 형태다."""
    p = FakeProvider(responses=["ok"], raises=[ProviderError("bad gateway", status_code=502), None])
    engine = Engine(
        p,
        retry=RetryPolicy(max_attempts=4, retry_on=(429, 500, 502, 503, 504), jitter=False,
                          base_delay_s=0),
        sleep=nosleep,
    )
    out = await collect(engine, reqs(1))
    assert out[0].text == "ok"
    assert p.call_count == 2


async def test_재시도_횟수를_소진하면_실패를_값으로_남긴다():
    """조용히 사라지면 안 된다. 예외로 올리면 500건 중 1건 때문에 실행이 죽는다."""
    p = FakeProvider(raises=[RateLimitError("429")] * 10)
    engine = Engine(p, retry=RetryPolicy(max_attempts=3, jitter=False, base_delay_s=0),
                    sleep=nosleep)
    out = await collect(engine, reqs(1))

    assert len(out) == 1
    assert out[0].text == ""
    assert "RateLimitError" in out[0].error
    assert out[0].provider_meta["attempts"] == 3
    assert engine.stats.failed == 1
    assert p.call_count == 3


async def test_한_건이_실패해도_나머지는_돈다():
    p = FakeProvider(responses=["ok"], raises=[None, AuthError("401"), None])
    engine = Engine(p, concurrency=1, retry=NO_JITTER, sleep=nosleep)
    out = await collect(engine, reqs(3))

    assert len(out) == 3
    assert sum(1 for r in out if r.error) == 1
    assert engine.stats.failed == 1


async def test_재시도_회차가_요청에_기록된다():
    p = FakeProvider(responses=["ok"], raises=[RateLimitError("429"), None])
    await collect(Engine(p, retry=NO_JITTER, sleep=nosleep), reqs(1))
    assert [c.attempt for c in p.calls] == [0, 1]


# --------------------------------------------------------------------- 캐시


async def test_같은_질문은_두_번_묻지_않는다():
    p = FakeProvider(responses=["답"], cost_per_call=0.008)
    cache = MemoryCache()
    engine = Engine(p, cache=cache)

    first = await collect(engine, reqs(1))
    second = await collect(engine, reqs(1))

    assert p.call_count == 1, "두 번째는 캐시에서 나와야 한다"
    assert first[0].from_cache is False
    assert second[0].from_cache is True
    assert second[0].text == "답"
    assert engine.stats.cost_usd == 0.0, "캐시 히트는 돈이 들지 않는다"


async def test_프롬프트가_바뀌면_캐시가_빗나간다():
    p = FakeProvider()
    cache = MemoryCache()
    await collect(Engine(p, cache=cache), [make_request(prompt="v3 프롬프트")])
    await collect(Engine(p, cache=cache), [make_request(prompt="v4 프롬프트")])
    assert p.call_count == 2, "옛 답을 새 프롬프트 결과로 착각하면 안 된다"


async def test_캐시를_끄거나_새로_받을_수_있다():
    p = FakeProvider()
    cache = MemoryCache()
    await collect(Engine(p, cache=cache), reqs(1))
    await collect(Engine(p, cache=cache, cache_mode=CacheMode.OFF), reqs(1))
    assert p.call_count == 2

    await collect(Engine(p, cache=cache, cache_mode="refresh"), reqs(1))
    assert p.call_count == 3, "refresh는 읽지 않고 새로 받는다"


async def test_실패한_응답은_캐시하지_않는다():
    """네트워크가 끊겨 실패한 걸 캐시하면 다음 실행도 영원히 실패한다."""
    cache = MemoryCache()
    p = FakeProvider(raises=[AuthError("401")])
    await collect(Engine(p, cache=cache, retry=NO_JITTER, sleep=nosleep), reqs(1))
    assert len(cache) == 0


async def test_디스크_캐시는_프로세스를_넘어_산다(tmp_path):
    p = FakeProvider(responses=["저장된 답"])
    await collect(Engine(p, cache=DiskCache(tmp_path / "c")), reqs(1))

    p2 = FakeProvider(responses=["새 답"])
    out = await collect(Engine(p2, cache=DiskCache(tmp_path / "c")), reqs(1))

    assert out[0].text == "저장된 답"
    assert p2.call_count == 0


# --------------------------------------------------------------------- 재개


async def test_이미_끝난_건은_건너뛴다():
    """480건에서 죽어도 481번부터 시작한다 — 4달러를 아낀다."""
    p = FakeProvider()
    engine = Engine(p)
    requests = reqs(3)
    done_key = engine.cache_key_for(requests[1])

    engine2 = Engine(p, checkpoint=MemoryCheckpoint({done_key}))
    out = await collect(engine2, requests)

    assert len(out) == 2
    assert engine2.stats.skipped == 1
    assert p.call_count == 2


async def test_성공한_것만_체크포인트에_남는다():
    p = FakeProvider(responses=["ok"], raises=[None, AuthError("401")])
    cp = MemoryCheckpoint()
    engine = Engine(p, concurrency=1, checkpoint=cp, retry=NO_JITTER, sleep=nosleep)
    await collect(engine, reqs(2))

    assert len(cp.completed_keys()) == 1, "실패한 건은 다음 실행에서 다시 시도해야 한다"


async def test_jsonl_체크포인트_왕복(tmp_path):
    from mproc.runner import JsonlCheckpoint

    path = tmp_path / "run.keys"
    p = FakeProvider()
    await collect(Engine(p, checkpoint=JsonlCheckpoint(path)), reqs(3))

    assert len(JsonlCheckpoint(path).completed_keys()) == 3

    p2 = FakeProvider()
    engine = Engine(p2, checkpoint=JsonlCheckpoint(path))
    out = await collect(engine, reqs(3))
    assert out == [] and engine.stats.skipped == 3 and p2.call_count == 0


# --------------------------------------------------------------------- 예산


async def test_예산을_넘기면_멈추지만_받은_결과는_버리지_않는다():
    p = FakeProvider(cost_per_call=0.008)
    engine = Engine(p, concurrency=1, budget_usd=0.01)

    got = []
    with pytest.raises(BudgetExceeded) as e:
        async for resp in engine.run(reqs(5)):
            got.append(resp)

    assert len(got) == 2, "이미 돈을 낸 응답은 내보낸 뒤에 멈춘다"
    assert p.call_count == 2, "상한을 넘긴 뒤로는 새로 부르지 않는다"
    assert "비용" in str(e.value)


async def test_요청수_상한():
    engine = Engine(FakeProvider(), concurrency=1, budget=Budget(max_requests=3))
    got = []
    with pytest.raises(BudgetExceeded):
        async for resp in engine.run(reqs(10)):
            got.append(resp)
    assert len(got) == 3


async def test_예산_안이면_그냥_끝난다():
    engine = Engine(FakeProvider(cost_per_call=0.001), budget_usd=5.0)
    out = await collect(engine, reqs(4))
    assert len(out) == 4


# --------------------------------------------------------------------- 동시성


async def test_동시에_부르면_빨라진다():
    """순차 33분 → 4분. 이 부품이 존재하는 이유."""
    p = FakeProvider(latency_ms=30, sleep=True)
    started = time.monotonic()
    out = await collect(Engine(p, concurrency=8), reqs(8))
    elapsed = time.monotonic() - started

    assert len(out) == 8
    assert elapsed < 0.15, f"8건이 순차로 돌았다 ({elapsed:.2f}s)"


async def test_동시성_상한을_넘지_않는다():
    peak = 0
    live = 0

    class Counting(FakeProvider):
        async def generate(self, req):
            nonlocal peak, live
            live += 1
            peak = max(peak, live)
            try:
                return await super().generate(req)
            finally:
                live -= 1

    await collect(Engine(Counting(latency_ms=10, sleep=True), concurrency=3), reqs(12))
    assert peak <= 3


async def test_잘못된_동시성은_거부한다():
    with pytest.raises(ValueError):
        Engine(FakeProvider(), concurrency=0)


# --------------------------------------------------------------------- 관측


async def test_이벤트로_진행상황을_밖에_흘린다():
    """엔진은 observability를 모른다. 관측은 밖에서 붙인다."""
    events = []
    p = FakeProvider(responses=["ok"], raises=[RateLimitError("429"), None])
    engine = Engine(
        p, cache=MemoryCache(), retry=NO_JITTER, sleep=nosleep,
        on_event=lambda name, payload: events.append(name),
    )
    await collect(engine, reqs(1))
    await collect(engine, reqs(1))

    assert "retry" in events
    assert "response" in events
    assert "cache_hit" in events


async def test_버스트_안에서는_기다리지_않는다():
    """burst 기본값은 rps와 같다. 10건은 한꺼번에 통과한다."""
    started = time.monotonic()
    await collect(Engine(FakeProvider(), concurrency=8, rate_limit=50), reqs(10))
    assert time.monotonic() - started < 0.05


async def test_버스트를_넘으면_속도가_눌린다():
    """동시성 상한과 다르다. 동시성은 '한 번에 몇 개', 레이트리밋은 '초당 몇 개'."""
    from mproc.runner import RateLimiter

    started = time.monotonic()
    await collect(
        Engine(FakeProvider(), concurrency=8, rate_limit=RateLimiter(rps=100, burst=1)),
        reqs(10),
    )
    elapsed = time.monotonic() - started
    assert elapsed >= 0.05, f"초당 100건 상한인데 10건이 {elapsed:.3f}s에 끝났다"


def test_잘못된_rps는_거부한다():
    from mproc.runner import RateLimiter

    with pytest.raises(ValueError):
        RateLimiter(rps=0)
