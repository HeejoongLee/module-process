"""실행 결과 저장 — 이 설계의 핵심 결정이 있는 곳.

모델의 **응답 원문을 통째로 영구 저장한다.** 왜냐하면:

    3주 뒤에 "총액 비교를 할 때 1원 오차는 봐주자"로 채점 기준을 바꾸고 싶어졌다고 하자.
    - 원문을 안 남겼다면 → 500건을 다시 호출. 4분, 5,000원.
    - 원문을 남겼다면   → 저장된 응답으로 채점만 다시. 2초, 0원.

한 줄씩 **바로** 덧붙여 쓴다(append-only). 버퍼에 모아 두면 죽는 순간 그 버퍼가 통째로 사라진다.
480건에서 죽어도 480건은 파일에 남아 있다.

    runs/<run_id>/
    ├─ manifest.json    실행 조건 — 재현의 근거
    └─ results.jsonl    케이스 한 건당 한 줄
"""

from __future__ import annotations

import json
import os
import random
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mproc.core import CaseRecord, RunManifest

__all__ = ["JsonlStore", "new_run_id", "utcnow"]

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


_last: tuple[int, int] = (0, 0)


def _encode(value: int, chars: int) -> str:
    return "".join(_CROCKFORD[(value >> shift) & 31] for shift in range((chars - 1) * 5, -5, -5))


def new_run_id() -> str:
    """ULID — 앞이 시간이라 **정렬하면 시간순**이 된다.

    UUID4는 정렬해도 의미가 없어서 `runs/` 폴더가 뒤죽박죽이 된다.

    같은 밀리초 안에서 두 번 만들면 뒷자리를 1 올린다. 그렇게 하지 않으면
    무작위 꼬리 때문에 **같은 밀리초의 두 ID가 시간 역순으로 정렬된다.**
    """
    global _last
    ms = int(time.time() * 1000)
    last_ms, last_tail = _last
    tail = last_tail + 1 if ms == last_ms else random.getrandbits(78)
    _last = (ms, tail)
    return _encode(ms, 10) + _encode(tail, 16)


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _without_media_bytes(record: CaseRecord) -> CaseRecord:
    """이미지 바이트는 기록에서 뺀다. **지문과 크기는 남긴다.**

    500건 × 200KB를 base64로 부풀려 한 줄씩 적으면 results.jsonl이 수백 MB가 되고,
    grep도 diff도 못 하게 된다. 원본은 데이터셋이 가리키는 자리에 그대로 있고,
    sha256이 "그때 그 이미지가 맞는가"에 답한다.
    """
    if not record.request.media:
        return record
    media = [
        m.model_copy(
            update={
                "data": None,
                "meta": {**m.meta, "stored_bytes": len(m.data) if m.data else 0},
            }
        )
        for m in record.request.media
    ]
    return record.model_copy(
        update={"request": record.request.model_copy(update={"media": media})}
    )


class JsonlStore:
    """`core.ResultStore` 프로토콜 구현.

    Args:
        root: 실행들이 쌓이는 폴더. 기본 `runs/`.
        run_id: 이어 쓸 실행. 생략하면 새로 만든다.
    """

    def __init__(
        self, root: str | os.PathLike[str] = "runs", run_id: str | None = None
    ) -> None:
        self.root = Path(root)
        self.run_id = run_id or new_run_id()
        self._file = None

    # ------------------------------------------------------------------ 경로

    def run_dir(self, run_id: str | None = None) -> Path:
        return self.root / (run_id or self.run_id)

    def manifest_path(self, run_id: str | None = None) -> Path:
        return self.run_dir(run_id) / "manifest.json"

    def results_path(self, run_id: str | None = None) -> Path:
        return self.run_dir(run_id) / "results.jsonl"

    # ------------------------------------------------------------- 쓰기

    def open_run(self, manifest: RunManifest) -> None:
        self.run_id = manifest.run_id
        d = self.run_dir()
        d.mkdir(parents=True, exist_ok=True)
        self.manifest_path().write_text(
            manifest.model_dump_json(indent=2), encoding="utf-8"
        )
        self._file = self.results_path().open("a", encoding="utf-8")

    def append(self, record: CaseRecord) -> None:
        if self._file is None:
            raise RuntimeError("open_run을 먼저 불러야 한다")
        self._file.write(_without_media_bytes(record).model_dump_json() + "\n")
        # 죽는 순간까지 쓴 것은 남아야 한다. 버퍼에 두면 그게 통째로 사라진다.
        self._file.flush()
        os.fsync(self._file.fileno())

    def close_run(self, totals: dict[str, Any]) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None
        path = self.manifest_path()
        if path.exists():
            manifest = RunManifest.model_validate_json(path.read_text(encoding="utf-8"))
            manifest.finished_at = utcnow()
            manifest.totals = totals
            path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    # ------------------------------------------------------------- 읽기

    def completed_keys(self, run_id: str | None = None) -> set[str]:
        """재개용. 이미 끝난 요청의 열쇠들.

        실패한 레코드는 **끝난 것으로 치지 않는다** — 다음 실행에서 다시 시도해야 한다.
        """
        keys: set[str] = set()
        for record in self.load_records(run_id):
            if record.response.error:
                continue
            if record.response.request_id:
                keys.add(record.response.request_id)
        return keys

    def load_records(self, run_id: str | None = None) -> Iterator[CaseRecord]:
        path = self.results_path(run_id)
        if not path.exists():
            return
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    yield CaseRecord.model_validate_json(line)

    def load_manifest(self, run_id: str | None = None) -> RunManifest:
        return RunManifest.model_validate_json(
            self.manifest_path(run_id).read_text(encoding="utf-8")
        )

    def list_runs(self) -> list[str]:
        """시간순. ULID라서 이름 정렬이 곧 시간 정렬이다."""
        if not self.root.exists():
            return []
        return sorted(p.name for p in self.root.iterdir() if (p / "manifest.json").exists())

    def totals(self, run_id: str | None = None) -> dict[str, Any]:
        try:
            return json.loads(self.manifest_path(run_id).read_text(encoding="utf-8")).get(
                "totals", {}
            )
        except OSError:
            return {}

    def __enter__(self) -> JsonlStore:
        return self

    def __exit__(self, *exc: object) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None
