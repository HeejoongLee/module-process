"""체크포인트 — 480번째에서 죽어도 481번부터 다시 시작하기 위해.

끝난 열쇠를 한 줄씩 **바로** 덧붙여 쓴다(append-only). 버퍼에 모아 두면
죽는 순간 그 버퍼가 통째로 사라진다.

`mproc-eval`의 `storage`와 역할이 겹쳐 보이지만 다르다. 이건 runner가 혼자 쓸 때를 위한
최소 장치이고, 평가 실행에서는 `storage`의 `completed_keys()`를 대신 넣으면 된다.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

__all__ = ["Checkpoint", "JsonlCheckpoint", "MemoryCheckpoint"]


class Checkpoint(Protocol):
    def completed_keys(self) -> set[str]: ...

    def mark(self, key: str) -> None: ...


class MemoryCheckpoint:
    def __init__(self, completed: set[str] | None = None) -> None:
        self._done = set(completed or ())

    def completed_keys(self) -> set[str]:
        return set(self._done)

    def mark(self, key: str) -> None:
        self._done.add(key)


class JsonlCheckpoint:
    """열쇠 한 줄씩. 파일이 곧 진행 상황이다."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def completed_keys(self) -> set[str]:
        if not self.path.exists():
            return set()
        with self.path.open(encoding="utf-8") as f:
            return {line.strip() for line in f if line.strip()}

    def mark(self, key: str) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(key + "\n")
            f.flush()
            os.fsync(f.fileno())
