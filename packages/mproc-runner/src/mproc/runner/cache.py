"""응답 캐시 — 어제 물어본 걸 오늘 또 물어보며 돈을 내지 않기 위해.

**틀린 캐시 히트가 제일 무섭다.** 그래서 열쇠는 `core.cache_key`가 만든다
(결과에 영향을 주는 모든 것이 들어간다). 여기서는 저장과 조회만 한다.

실패한 응답(`error`가 채워진 것)은 저장하지 않는다. 네트워크가 끊겨서 실패한 걸
캐시해 두면 다음 실행도 영원히 실패한다.
"""

from __future__ import annotations

import os
import tempfile
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from mproc.core import ModelResponse

__all__ = ["Cache", "CacheMode", "MemoryCache", "DiskCache"]


class CacheMode(StrEnum):
    READ_WRITE = "read_write"  # 기본. 읽고 쓴다
    READ_ONLY = "read_only"  # 있으면 쓰고, 새로 저장하지 않는다
    OFF = "off"  # 아예 쓰지 않는다
    REFRESH = "refresh"  # 읽지 않고 무조건 새로 불러 덮어쓴다

    @property
    def reads(self) -> bool:
        return self in (CacheMode.READ_WRITE, CacheMode.READ_ONLY)

    @property
    def writes(self) -> bool:
        return self in (CacheMode.READ_WRITE, CacheMode.REFRESH)


class Cache(Protocol):
    def get(self, key: str) -> ModelResponse | None: ...

    def put(self, key: str, resp: ModelResponse) -> None: ...


class MemoryCache:
    """프로세스 안에서만 사는 캐시. 테스트와 단발 실행용."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, key: str) -> ModelResponse | None:
        raw = self._data.get(key)
        return ModelResponse.model_validate_json(raw) if raw else None

    def put(self, key: str, resp: ModelResponse) -> None:
        if resp.error:
            return
        self._data[key] = resp.model_dump_json()

    def __len__(self) -> int:
        return len(self._data)


class DiskCache:
    """열쇠 하나에 파일 하나. 앞 2글자로 디렉터리를 나눈다.

    한 폴더에 파일 50만 개가 쌓이면 파일시스템이 느려진다.
    """

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.root = Path(path)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> ModelResponse | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            return ModelResponse.model_validate_json(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            # 깨진 캐시 파일 하나가 실행 전체를 죽이면 안 된다. 없는 셈 친다.
            return None

    def put(self, key: str, resp: ModelResponse) -> None:
        if resp.error:
            return
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # 같은 캐시를 여러 프로세스가 쓸 수 있다. 반쯤 쓰인 파일이 남지 않게 원자적으로 바꾼다.
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(resp.model_dump_json())
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
