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
    totals: dict[str, Any] = field(default_factory=dict)  # 집계 결과 전체
    stopped_reason: str | None = None

    def as_totals(self) -> dict[str, Any]:
        """manifest에 남길 지표. 집계는 aggregators가 하고 여기서 실행 정보를 얹는다."""
        totals = dict(self.totals)
        totals.setdefault("cases", self.cases)
        totals["cases"] = self.cases
        totals["duration_s"] = round(self.duration_s, 2)
        totals["cost_usd"] = round(self.cost_usd, 6)
        if self.stopped_reason:
            totals["stopped_reason"] = self.stopped_reason
        return totals


class _StoreCheckpoint:
    """저장소를 재개용 체크포인트로 쓰는 어댑터.

    `storage`가 이미 끝난 것을 알고 있으므로 체크포인트 파일을 따로 둘 이유가 없다.
    기록은 `append`가 하므로 `mark`는 할 일이 없다.

    Args:
        expected: 열쇠 하나가 케이스 몇 개를 책임지는가. 프롬프트가 똑같은 케이스가
            둘이면 호출은 한 번이지만 레코드는 둘이어야 한다. 그 둘 사이에서
            중단되었다면 **아직 끝난 것이 아니다** — 열쇠만 보고 건너뛰면 한 건이
            영영 비어 있게 된다.
    """

    def __init__(self, store: Any, run_id: str, expected: dict[str, int] | None = None) -> None:
        self._store = store
        self._run_id = run_id
        self._expected = expected or {}

    def completed_keys(self) -> set[str]:
        done = set(self._store.completed_keys(self._run_id))
        if not self._expected:
            return done

        written: dict[str, int] = {}
        for record in self._store.load_records(self._run_id):
            if not record.response.error and record.response.request_id:
                written[record.response.request_id] = written.get(record.response.request_id, 0) + 1
        return {key for key in done if written.get(key, 0) >= self._expected.get(key, 1)}

    def mark(self, key: str) -> None:
        return None


def _recorded_cases(store: Any, run_id: str) -> set[str]:
    """이미 레코드가 있는 케이스들. 재개할 때 같은 케이스를 두 번 쓰지 않으려고 본다."""
    load = getattr(store, "load_records", None)
    if load is None:
        return set()
    return {r.case_id for r in load(run_id) if not r.response.error}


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
        by_case[case.id] = req
        # 같은 프롬프트를 만드는 케이스가 둘 이상일 수 있다. 응답 하나를 둘 다에게 준다.
        key = engine.cache_key_for(req)
        if key not in by_key:
            # **같은 프롬프트를 두 번 보내지 않는다.** 보내면 응답이 둘 오고, 아래
            # 팬아웃이 그 각각에 대해 케이스 전부를 기록해 레코드가 제곱으로 불어난다
            # (200건 골든셋에서 204개가 나와서 발견했다). 캐시가 꺼져 있으면 돈도 두 번 낸다.
            requests.append(req)
        by_key.setdefault(key, []).append(case)

    done_cases: set[str] = set()
    if resume:
        engine.checkpoint = _StoreCheckpoint(
            store, manifest.run_id, {k: len(v) for k, v in by_key.items()}
        )
        done_cases = _recorded_cases(store, manifest.run_id)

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
                if case.id in done_cases:
                    # 이 열쇠는 다시 물었지만, 이 케이스는 이미 기록이 있다.
                    # 프롬프트가 같은 케이스 둘 사이에서 중단됐을 때 생긴다.
                    continue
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
    """지표는 파일에 쌓인 것 전부에서 뽑는다. 집계 자체는 aggregators의 일이다."""
    from mproc.aggregators import aggregate

    load = getattr(store, "load_records", None)
    if load is None:  # pragma: no cover - 읽기를 지원하지 않는 저장소
        result.records = result.written
        return

    totals = aggregate(load(run_id))
    result.totals = totals
    result.records = totals["records"]
    result.failed = totals["failed"]
    result.parse_failed = round(totals["parse_failure_rate"] * totals["records"])
    result.scores = {name: totals[name] for name in totals.get("scorers", [])}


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
