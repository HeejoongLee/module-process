"""mproc.datasets — 테스트 케이스 로딩 · 검증 · 샘플링 · 분할.

로딩할 때 거절하는 것들이 있다. 나중에 조용히 틀린 결과를 내는 것보다
지금 시끄럽게 실패하는 편이 낫다 — version 없음, id 중복.
"""

from mproc.datasets.jsonl import JsonlDataset, filter_by_tags, sample, split

__all__ = ["JsonlDataset", "sample", "filter_by_tags", "split"]
