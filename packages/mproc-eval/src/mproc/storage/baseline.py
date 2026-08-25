"""베이스라인 — "이것이 지금의 기준이다"라고 못 박아 둔 실행 하나.

실행 폴더를 그냥 가리키게 하지 않고 **요약을 복사해서** 따로 둔다. 이유는 둘이다.

1. 실행 폴더는 지워진다. 디스크가 차서, 정리 스크립트가 돌아서, CI 캐시가 만료돼서.
   기준이 사라지면 그날부터 게이트는 아무것도 막지 못한다.
2. 기준은 **의도적으로** 바뀌어야 한다. 승격은 사람이 명령을 쳐서 일어나고,
   그 흔적(`promoted_at`, `promoted_from`)이 파일에 남는다.

`runs/_baselines/<이름>.json`에 쌓인다. 밑줄로 시작하므로 `list_runs()`가
실행으로 착각하지 않는다.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

__all__ = ["BaselineStore"]

_SAFE = re.compile(r"^[A-Za-z0-9._가-힣-]+$")


class BaselineStore:
    """이름 -> 요약 딕셔너리."""

    def __init__(self, root: str | os.PathLike[str] = "runs", dirname: str = "_baselines") -> None:
        self.dir = Path(root) / dirname

    def path(self, name: str) -> Path:
        if not _SAFE.match(name or ""):
            # 이름이 곧 파일 경로가 된다. ../로 밖에 쓰게 두지 않는다.
            raise ValueError(f"베이스라인 이름에 쓸 수 없는 글자가 있다: {name!r}")
        return self.dir / f"{name}.json"

    def promote(self, name: str, summary: dict[str, Any], *, now: str | None = None) -> Path:
        """이 실행을 기준으로 삼는다. 같은 이름이 있으면 덮어쓴다 -- 그게 승격이다."""
        path = self.path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            **summary,
            "baseline_name": name,
            "promoted_from": summary.get("run_id"),
            "promoted_at": now or _utcnow(),
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)  # 중간에 죽어도 반쪽짜리 기준이 남지 않는다
        return path

    def load(self, name: str) -> dict[str, Any] | None:
        path = self.path(name)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def names(self) -> list[str]:
        if not self.dir.exists():
            return []
        return sorted(p.stem for p in self.dir.glob("*.json"))

    def remove(self, name: str) -> bool:
        path = self.path(name)
        if not path.exists():
            return False
        path.unlink()
        return True


def _utcnow() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="seconds")
