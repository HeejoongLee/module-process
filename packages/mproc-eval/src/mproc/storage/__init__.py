"""mproc.storage — manifest + 레코드(JSONL).

응답 원문을 통째로 영구 저장한다. 채점 기준을 바꿔도 모델을 다시 부르지 않기 위해서다.

| 무엇 | 어디에 |
|---|---|
| 실행 하나 | `runs/<run_id>/manifest.json` + `results.jsonl` |
| 베이스라인 | `runs/_baselines/<이름>.json` (요약 사본) |

베이스라인이 사본인 이유는 `baseline.py`에 적어 두었다.
"""

from mproc.storage.baseline import BaselineStore
from mproc.storage.jsonl import JsonlStore, new_run_id, utcnow

__all__ = ["JsonlStore", "BaselineStore", "new_run_id", "utcnow"]
