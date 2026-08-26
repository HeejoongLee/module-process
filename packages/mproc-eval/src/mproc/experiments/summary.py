"""실행 하나를 요약 딕셔너리 한 벌로 접는다.

**게이트와 리포트가 함께 쓰는 유일한 모양이다.** 둘 다 저장소를 모르고, 서로도
모른다(경계 계약이 금지한다). 그래서 "실행 하나"를 표현하는 납작한 딕셔너리를
여기서 만들어 넘긴다.

    {
      "run_id", "name", "started_at", "finished_at",
      "dataset": {"name", "version", "size"},
      "provider": {"id", "model", ...},
      "prompt_version", "code_version", "config_hash",
      "totals": {...},                  # aggregators가 낸 지표 전부
      "case_pass": {case_id: bool},     # 케이스 단위 통과 여부
      "case_scores": {case_id: {scorer: score}},
    }

`case_pass`가 따로 있는 이유: 평균만으로는 **3개가 고쳐지고 3개가 깨진 것**과
**아무 일도 없던 것**을 구별할 수 없다.

`case_scores`가 있는 이유는 더 크다. 두 실행은 **같은 골든셋을 풀었다.** 그런데
평균 두 개만 비교하면 그 짝을 버리는 셈이고, 케이스마다 원래 다른 난이도가
전부 잡음으로 들어온다. 짝을 살리면 같은 골든셋에서 판정 분해능이 네 배 가까이
올라간다 -- 200건 기준으로 7.9%p에서 2.0%p로. 게이트가 이걸 쓴다.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from mproc.core import CaseRecord, RunManifest

__all__ = ["build_summary", "case_passed", "summary_from_manifest"]


def case_passed(record: CaseRecord) -> bool:
    """이 케이스는 통과했는가.

    호출이 실패했거나 파싱이 깨졌으면 채점 결과를 볼 것도 없이 실패다.
    `passed`를 채우지 않는 채점자(점수만 내는 것들)는 판단에서 뺀다 --
    0.73점이 통과인지 아닌지는 그 채점자가 정할 일이지 여기서 추측할 일이 아니다.
    """
    if record.response.error:
        return False
    if record.parsed is not None and not record.parsed.ok:
        return False
    return all(s.passed for s in record.scores if s.passed is not None)


def build_summary(
    manifest: RunManifest,
    records: Iterable[CaseRecord] | None = None,
    *,
    totals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """manifest + 레코드 -> 요약.

    `totals`를 주면 그것을 쓰고, 없으면 manifest에 저장된 것을 쓴다.
    레코드를 주면 `case_pass`가 채워진다 -- 없으면 뒤집힘 판정은 그냥 건너뛴다.
    """
    case_pass: dict[str, bool] = {}
    case_scores: dict[str, dict[str, float]] = {}
    for record in records or ():
        case_pass[record.case_id] = case_passed(record)
        if record.scores:
            case_scores[record.case_id] = {s.scorer: s.score for s in record.scores}

    return {
        "run_id": manifest.run_id,
        "name": manifest.name,
        "started_at": manifest.started_at,
        "finished_at": manifest.finished_at,
        "dataset": dict(manifest.dataset),
        "provider": dict(manifest.provider),
        "prompt_version": manifest.prompt_version,
        "code_version": manifest.code_version,
        "config_hash": manifest.config_hash,
        "totals": dict(totals if totals is not None else manifest.totals),
        "case_pass": case_pass,
        "case_scores": case_scores,
    }


def summary_from_manifest(manifest: RunManifest) -> dict[str, Any]:
    """레코드를 읽지 않고 manifest만으로 만든 요약. 목록·리더보드용."""
    return build_summary(manifest)
