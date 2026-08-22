"""배치 실행 엔진.

`runner`는 파이프라인의 한 칸이 아니라 **모델 호출을 감싸는 껍데기**다.
동시성 · 재시도 · 캐시 · 재개 · 예산을 맡고, **채점은 모른다.**

프로바이더는 생성자로 주입받는다. `mproc.providers`를 import 하지 않는다 —
`core.Provider` 프로토콜을 만족하면 클라우드든 자체 서버든 테스트용 페이크든 들어간다.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from mproc.core import (
    BudgetExceeded,
    MediaPayload,
    ModelRequest,
    ModelResponse,
    Provider,
    cache_key,
    sha256_bytes,
)
from mproc.runner.budget import Budget
from mproc.runner.cache import Cache, CacheMode
from mproc.runner.checkpoint import Checkpoint
from mproc.runner.ratelimit import RateLimiter
from mproc.runner.retry import RetryPolicy

__all__ = ["Engine", "RunStats"]

log = logging.getLogger("mproc.runner")


@dataclass
class RunStats:
    """실행 중 벌어진 일. 진행률 표시와 사후 보고의 재료."""

    total: int = 0
    completed: int = 0
    from_cache: int = 0
    retried: int = 0
    failed: int = 0
    skipped: int = 0
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _media_fingerprint(m: MediaPayload) -> str:
    """캐시 열쇠에 들어갈 이미지 지문.

    파일명이나 경로로 판단하면 안 된다 — 이름은 같은데 내용이 바뀌었을 수 있다.
    """
    if m.sha256:
        return m.sha256
    if m.data:
        return sha256_bytes(m.data)
    return "url:" + m.url if m.url else "empty"


class Engine:
    """대량 호출을 관리하는 부품.

    사용 예는 패키지 docstring(`mproc.runner`)에 있다.

    Args:
        provider: `core.Provider`. 이 자리에 무엇이 오는지 엔진은 모른다.
        concurrency: 동시에 진행할 요청 수. 클라우드 8, 자체 호스팅 32 정도.
        retry: 재시도 정책. `RetryPolicy(max_attempts=1)`이면 재시도하지 않는다.
        cache: get/put을 가진 무엇이든. None이면 캐시 없음.
        cache_mode: read_write / read_only / off / refresh.
        budget, budget_usd: 지출 상한. 넘겨도 **그 응답까지는 내보낸 뒤** 멈춘다.
        checkpoint: 이미 끝난 열쇠를 아는 무엇이든. 재개의 근거.
        rate_limit: 초당 요청 수 상한. 숫자를 주면 그 값으로 RateLimiter를 만든다.
        on_event: (이름, 정보)를 받는 콜백. 진행률 표시용.
            엔진은 observability를 모른다 — 관측은 밖에서 붙인다.
        sleep: 재시도 대기 함수. 테스트에서 시간을 건너뛰려고 바꿔 끼운다.
    """

    def __init__(
        self,
        provider: Provider,
        *,
        concurrency: int = 8,
        retry: RetryPolicy | None = None,
        cache: Cache | None = None,
        cache_mode: CacheMode | str = CacheMode.READ_WRITE,
        budget: Budget | None = None,
        budget_usd: float | None = None,
        checkpoint: Checkpoint | None = None,
        rate_limit: RateLimiter | float | None = None,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency는 1 이상이어야 한다")
        if budget is not None and budget_usd is not None:
            raise ValueError("budget과 budget_usd 중 하나만 준다")

        self.provider = provider
        self.concurrency = concurrency
        self.retry = retry if retry is not None else RetryPolicy()
        self.cache = cache
        self.cache_mode = CacheMode(cache_mode)
        self.budget = budget or Budget(max_usd=budget_usd)
        self.checkpoint = checkpoint
        self.rate_limit = (
            RateLimiter(rate_limit) if isinstance(rate_limit, (int, float)) else rate_limit
        )
        self.on_event = on_event
        self._sleep = sleep
        self.stats = RunStats()

    # ------------------------------------------------------------------ 공개

    def cache_key_for(self, req: ModelRequest) -> str:
        """이 요청의 열쇠. 캐시·재개·request_id가 전부 이 값을 쓴다."""
        return cache_key(
            provider_id=self.provider.id,
            model=str(getattr(self.provider, "model", "")),
            params=req.params,
            system=req.system,
            prompt=req.prompt,
            media_sha=[_media_fingerprint(m) for m in req.media],
            prompt_version=req.prompt_version,
        )

    async def run(self, requests: Iterable[ModelRequest]) -> AsyncIterator[ModelResponse]:
        """요청을 흘려 넣고 **끝나는 대로** 응답을 내보낸다.

        순서는 보장하지 않는다. 순서가 필요하면 `resp.request_id`로 맞춘다.
        """
        self.stats = RunStats()
        done_keys = self.checkpoint.completed_keys() if self.checkpoint else set()
        it = iter(requests)
        pending: set[asyncio.Task[ModelResponse]] = set()
        exhausted = False

        try:
            while True:
                while not exhausted and len(pending) < self.concurrency:
                    if self.budget.exceeded:
                        exhausted = True
                        break
                    try:
                        req = next(it)
                    except StopIteration:
                        exhausted = True
                        break
                    self.stats.total += 1
                    key = self.cache_key_for(req)
                    if key in done_keys:
                        self.stats.skipped += 1
                        self._emit("skip", {"key": key, "case_id": req.case_id})
                        continue
                    pending.add(asyncio.create_task(self._one(req, key)))

                if not pending:
                    break

                finished, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for task in finished:
                    yield task.result()
        finally:
            for task in pending:
                task.cancel()

        if self.budget.exceeded:
            # 여기까지 온 응답은 전부 내보낸 뒤에 던진다. 이미 낸 돈을 버리지 않는다.
            raise BudgetExceeded(self.budget.reason)

    def run_sync(self, requests: Iterable[ModelRequest]) -> list[ModelResponse]:
        """async를 쓰지 않는 코드에서 부르는 통로.

        이미 이벤트 루프가 돌고 있으면 쓸 수 없다 — 그 경우엔 run()을 쓴다.
        """

        async def collect() -> list[ModelResponse]:
            return [r async for r in self.run(requests)]

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(collect())
        raise RuntimeError("이미 이벤트 루프 안이다. run_sync 대신 run()을 쓴다")

    # ------------------------------------------------------------------ 내부

    def _emit(self, name: str, payload: dict[str, Any]) -> None:
        if self.on_event:
            self.on_event(name, payload)

    async def _one(self, req: ModelRequest, key: str) -> ModelResponse:
        if self.cache is not None and self.cache_mode.reads:
            hit = self.cache.get(key)
            if hit is not None:
                hit.from_cache = True
                hit.request_id = key
                self.stats.from_cache += 1
                self._emit("cache_hit", {"key": key, "case_id": req.case_id})
                return self._finish(hit, key)

        resp = await self._call_with_retry(req, key)

        if self.cache is not None and self.cache_mode.writes:
            self.cache.put(key, resp)
        return self._finish(resp, key)

    def _finish(self, resp: ModelResponse, key: str) -> ModelResponse:
        self.budget.charge(resp)
        self.stats.completed += 1
        self.stats.cost_usd += 0.0 if resp.from_cache else resp.cost_usd
        self.stats.input_tokens += resp.usage.input_tokens
        self.stats.output_tokens += resp.usage.output_tokens
        if resp.error:
            self.stats.failed += 1
        if self.checkpoint is not None and not resp.error:
            self.checkpoint.mark(key)
        self._emit("response", {"key": key, "error": resp.error, "cost_usd": resp.cost_usd})
        return resp

    async def _call_with_retry(self, req: ModelRequest, key: str) -> ModelResponse:
        attempts = max(1, self.retry.max_attempts)
        last: BaseException | None = None
        attempt = 0

        for attempt in range(1, attempts + 1):
            if self.rate_limit is not None:
                await self.rate_limit.acquire()
            try:
                sent = (
                    req
                    if req.attempt == attempt - 1
                    else req.model_copy(update={"attempt": attempt - 1})
                )
                resp = await self.provider.generate(sent)
                resp.request_id = key
                return resp
            except Exception as e:  # noqa: BLE001 - 실패를 값으로 바꾸는 것이 이 함수의 일
                last = e
                if not self.retry.should_retry(e) or attempt == attempts:
                    break
                delay = self.retry.delay_for(attempt, e)
                self.stats.retried += 1
                self._emit(
                    "retry",
                    {"key": key, "attempt": attempt, "delay_s": delay, "error": str(e)},
                )
                log.warning("재시도 %d/%d (%.2fs 후): %s", attempt, attempts, delay, e)
                await self._sleep(delay)

        # 실패 보존 — 조용히 사라지면 안 된다.
        # 예외를 그대로 올리면 500건 중 1건 때문에 실행 전체가 죽는다.
        return ModelResponse(
            text="",
            error=type(last).__name__ + ": " + str(last),
            request_id=key,
            provider_meta={"attempts": attempt, "provider": self.provider.id},
        )
