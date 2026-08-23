"""실행 루프 — 부품들을 이어 붙이는 곳.

    [1] Dataset → [2] Media → [3] Prompt → [4] Provider → [5] Parser → [6] Scorer
                                    │                          ▲
                       ① 응답 원문 저장 │                          │ replay
                                    ▼                          │
                             [7] Storage ──────────────────────┘

**여기가 유일하게 `runner`를 직접 부르는 자리다**(허용된 예외 2개 중 하나).
나머지 부품은 전부 인자로 받는다 — 이 함수는 데이터셋이 JSONL인지, 프로바이더가
Anthropic인지, 채점자가 몇 개인지 모른다.

조립은 `cli`와 `config`가 한다. 여기는 실행만 한다.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from mproc.core import (
    BudgetExceeded,
    CaseRecord,
    Dataset,
    GenParams,
    MediaPayload,
    ModelRequest,
    ParsedOutput,
    ScoreResult,
    TestCase,
)

__all__ = ["run_pipeline", "RunResult"]

log = logging.getLogger("mproc.experiments")


@dataclass
class RunResult:
    """이번 세션에서 벌어진 일 + 실행 전체의 지표.

    이어한 실행에서 둘은 다르다. 이번에 2건을 돌렸어도 **실행은 10건짜리다.**
    manifest에 남는 지표는 항상 실행 전체를 말해야 한다 — 그게 나중에 비교의 기준이 된다.
    """

    run_id: str
    cases: int = 0  # 데이터셋 크기
    records: int = 0  # 파일에 쌓인 전체 레코드 (이어한 것 포함)
    written: int = 0  # 이번 세션에 쓴 것
    skipped: int = 0
    failed: int = 0  # 실행 전체
    parse_failed: int = 0  # 실행 전체
    duration_s: float = 0.0  # 이번 세션
    cost_usd: float = 0.0  # 실행 전체 (이전 세션 비용 포함)
    session_cost_usd: float = 0.0
    scores: dict[str, float] = field(default_factory=dict)  # 실행 전체
    stopped_reason: str | None = None

    def as_totals(self) -> dict[str, Any]:
        n = self.records or self.written
        totals: dict[str, Any] = {
            "cases": self.cases,
            "records": n,
            "failed": self.failed,
            "parse_failure_rate": round(self.parse_failed / n, 4) if n else 0.0,
            "duration_s": round(self.duration_s, 2),
            "cost_usd": round(self.cost_usd, 6),
            **{k: round(v, 4) for k, v in self.scores.items()},
        }
        if self.stopped_reason:
            totals["stopped_reason"] = self.stopped_reason
        return totals


class _StoreCheckpoint:
    """저장소를 재개용 체크포인트로 쓰는 어댑터.

    `storage`가 이미 끝난 것을 알고 있으므로 체크포인트 파일을 따로 둘 이유가 없다.
    기록은 `append`가 하므로 `mark`는 할 일이 없다.
    """

    def __init__(self, store: Any, run_id: str) -> None:
        self._store = store
        self._run_id = run_id

    def completed_keys(self) -> set[str]:
        return set(self._store.completed_keys(self._run_id))

    def mark(self, key: str) -> None:
        return None


async def run_pipeline(
    *,
    dataset: Dataset,
    renderer: Any,
    engine: Any,
    store: Any,
    manifest: Any,
    parser: Any = None,
    scorers: list[Any] | None = None,
    params: GenParams | None = None,
    media_store: Any = None,
    resume: bool = False,
    on_case: Callable[[CaseRecord], None] | None = None,
) -> RunResult:
    """데이터셋 한 벌을 끝까지 흘려보낸다.

    Args:
        renderer: `core.PromptRenderer`.
        engine: `mproc.runner.Engine`.
        store: `core.ResultStore`.
        manifest: 이 실행의 조건. `store.open_run`에 그대로 넘어간다.
        parser: `core.Parser`. None이면 파싱 단계를 건너뛴다.
        scorers: `core.Scorer` 목록.
        params: 모든 요청에 쓸 생성 파라미터.
        media_store: `core.MediaStore`. 케이스에 미디어가 있으면 필요하다(M3).
        resume: True면 이미 끝난 요청을 건너뛴다.
        on_case: 케이스 하나가 끝날 때마다 부르는 콜백. 진행률 표시용.
    """
    scorers = scorers or []
    result = RunResult(run_id=manifest.run_id, cases=len(dataset.cases))
    started = time.perf_counter()

    # --- 요청 만들기: 케이스 → 프롬프트 → 요청 ---------------------------
    requests: list[ModelRequest] = []
    by_case: dict[str, ModelRequest] = {}
    by_key: dict[str, list[TestCase]] = {}
    for case in dataset.cases:
        system, prompt = renderer.render(case)
        req = ModelRequest(
            prompt=prompt,
            system=system,
            media=await _payloads(case, media_store),
            params=params or GenParams(),
            case_id=case.id,
            prompt_version=getattr(renderer, "version", None),
        )
        requests.append(req)
        by_case[case.id] = req
        # 같은 프롬프트를 만드는 케이스가 둘 이상일 수 있다. 응답 하나를 둘 다에게 준다.
        by_key.setdefault(engine.cache_key_for(req), []).append(case)

    if resume:
        engine.checkpoint = _StoreCheckpoint(store, manifest.run_id)

    # 이어하는 실행이면 이전 세션의 비용을 이어받는다. 실행의 총비용은 세션의 합이다.
    prior_cost = 0.0
    if resume:
        try:
            prior_cost = float((store.totals(manifest.run_id) or {}).get("cost_usd", 0.0))
        except (AttributeError, OSError, ValueError, TypeError):
            prior_cost = 0.0

    store.open_run(manifest)

    try:
        async for resp in engine.run(requests):
            cases = by_key.get(resp.request_id or "", [])
            if not cases:
                log.warning("응답에 대응하는 케이스를 찾지 못했다: %s", resp.request_id)
                continue

            parsed = parser.parse(resp) if parser is not None else None

            for case in cases:
                scores = await _score(scorers, case, parsed, resp)

                record = CaseRecord(
                    run_id=manifest.run_id,
                    case_id=case.id,
                    attempt=0,
                    request=by_case[case.id],
                    response=resp,
                    parsed=parsed,
                    scores=scores,
                    tags=case.tags,
                )
                store.append(record)
                result.written += 1
                if on_case is not None:
                    on_case(record)
    except BudgetExceeded as e:
        # 예산이 끊었다. 지금까지의 결과는 이미 파일에 있다 — 그게 이 구조의 요점이다.
        result.stopped_reason = f"예산 상한: {e}"
        log.warning("예산 상한으로 중단: %s", e)

    result.skipped = engine.stats.skipped
    result.session_cost_usd = engine.stats.cost_usd
    result.cost_usd = prior_cost + engine.stats.cost_usd
    result.duration_s = time.perf_counter() - started

    # 지표는 **파일에 쌓인 것 전부**에서 뽑는다. 이번 세션 것만 세면
    # 이어한 실행의 manifest가 거짓말을 한다.
    _aggregate_from_store(store, manifest.run_id, result)

    store.close_run(result.as_totals())
    return result


def _aggregate_from_store(store: Any, run_id: str, result: RunResult) -> None:
    load = getattr(store, "load_records", None)
    if load is None:
        result.records = result.written
        return

    per_scorer: dict[str, list[float]] = {}
    records = failed = parse_failed = 0
    for record in load(run_id):
        records += 1
        if record.response.error:
            failed += 1
        if record.parsed is not None and not record.parsed.ok:
            parse_failed += 1
        for score in record.scores:
            per_scorer.setdefault(score.scorer, []).append(score.score)

    result.records = records
    result.failed = failed
    result.parse_failed = parse_failed
    result.scores = {k: sum(v) / len(v) for k, v in per_scorer.items() if v}


async def _score(
    scorers: list[Any], case: TestCase, parsed: ParsedOutput | None, resp: Any
) -> list[ScoreResult]:
    out: list[ScoreResult] = []
    for scorer in scorers:
        if getattr(scorer, "requires_reference", False) and case.expected is None:
            continue  # 정답이 없는 케이스는 그 채점자를 건너뛴다
        try:
            out.append(await scorer.score(case, parsed, resp))
        except Exception as e:  # noqa: BLE001 - 채점자 하나가 실행 전체를 죽이면 안 된다
            log.exception("채점 실패 (%s, 케이스 %s)", getattr(scorer, "name", scorer), case.id)
            out.append(
                ScoreResult(
                    scorer=str(getattr(scorer, "name", "unknown")),
                    score=0.0,
                    passed=False,
                    detail={"error": f"{type(e).__name__}: {e}"},
                )
            )
    return out


async def _payloads(case: TestCase, media_store: Any) -> list[MediaPayload]:
    if not case.media:
        return []
    if media_store is None:
        raise ValueError(
            f"케이스 {case.id}에 미디어가 있는데 media_store가 없다. "
            "VLM 경로를 쓰려면 media_store를 주어야 한다"
        )
    return [await media_store.to_payload(ref) for ref in case.media]
