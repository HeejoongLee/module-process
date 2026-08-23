"""mproc.storage — manifest + 레코드(JSONL).

응답 원문을 통째로 영구 저장한다. 채점 기준을 바꿔도 모델을 다시 부르지 않기 위해서다.
Parquet과 인덱스는 M4.
"""

from mproc.storage.jsonl import JsonlStore, new_run_id, utcnow

__all__ = ["JsonlStore", "new_run_id", "utcnow"]
