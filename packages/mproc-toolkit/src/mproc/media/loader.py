"""미디어 로딩 — 참조를 모델이 바로 받는 형태로 바꾼다.

    MediaRef(uri="file://data/media/r0142.jpg")   # 아직 로딩되지 않은 참조
      ↓ 읽기 · 리사이즈 · 인코딩 · 지문 계산
    MediaPayload(mime, data, sha256, meta)        # 프로바이더가 바로 쓰는 형태

**providers는 이 모듈을 모른다.** `core.MediaPayload`를 받을 뿐이고,
그것을 만드는 일은 여기서 한다 — 경계의 핵심이다.

sha256이 왜 중요한가: 이 지문이 캐시 열쇠에 들어간다. 파일 이름이나 경로로 판단하면
안 된다 — **파일명은 같은데 내용이 바뀌었을 수 있다.**
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import url2pathname

from mproc.core import MediaPayload, MediaRef, sha256_bytes
from mproc.media.transform import guess_mime, probe, resize_to_max_edge

__all__ = ["MediaLoader"]

log = logging.getLogger("mproc.media")


class MediaLoader:
    """`core.MediaStore` 프로토콜 구현.

    ```python
    # pip install mproc-toolkit[image]
    from mproc.media import MediaLoader

    loader = MediaLoader(max_edge=1568, cache_dir=".media")
    payload = await loader.to_payload(MediaRef(uri="photo.jpg"))
    ```

    Args:
        max_edge: 긴 변의 상한(px). `None`이면 리사이즈하지 않고 pillow도 필요 없다.
            1568은 영수증 글자를 읽기에 충분하면서 토큰을 4배 아끼는 지점이다.
        cache_dir: 리사이즈 결과를 캐시할 폴더. 같은 이미지를 500번 줄이지 않는다.
        quality: JPEG 품질.
        remote: 원격 URI(`https://`)를 어떻게 다룰지.
            `"url"`(기본) — 내려받지 않고 URL 그대로 프로바이더에 넘긴다.
            `"fetch"` — httpx로 내려받아 리사이즈한다(`[image]` + httpx 필요).
    """

    def __init__(
        self,
        *,
        max_edge: int | None = 1568,
        cache_dir: str | os.PathLike[str] | None = None,
        quality: int = 85,
        remote: str = "url",
    ) -> None:
        self.max_edge = max_edge
        self.quality = quality
        self.remote = remote
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ 경로

    @staticmethod
    def _local_path(uri: str) -> Path | None:
        r"""`file://...` 또는 평범한 경로를 Path로. 원격이면 None.

        Windows 주의: `C:\Users\...`를 urlparse에 넣으면 스킴이 `c`로 잡힌다.
        한 글자 스킴은 URL이 아니라 **드라이브 문자**다 — 이걸 놓치면 로컬 파일이
        전부 원격으로 취급되어 아무것도 읽히지 않는다.
        """
        parsed = urlparse(uri)
        if parsed.scheme == "file":
            # url2pathname이 `/C:/x` → 드라이브 경로로, `%20` → 공백으로 되돌린다.
            return Path(url2pathname(parsed.path))
        if parsed.scheme == "" or len(parsed.scheme) == 1:
            return Path(uri)
        return None

    def _cache_paths(self, source_sha: str) -> tuple[Path, Path] | None:
        if self.cache_dir is None:
            return None
        key = f"{source_sha[:32]}-{self.max_edge}-{self.quality}"
        return self.cache_dir / f"{key}.bin", self.cache_dir / f"{key}.json"

    # ------------------------------------------------------------------ 읽기

    async def _read(self, uri: str) -> bytes:
        path = self._local_path(uri)
        if path is not None:
            if not path.exists():
                raise FileNotFoundError(f"미디어 파일이 없다: {path}")
            # 500건을 동시에 돌릴 때 파일 읽기가 이벤트 루프를 막으면 안 된다.
            return await asyncio.to_thread(path.read_bytes)

        if self.remote != "fetch":
            raise ValueError(f"원격 URI를 내려받지 않는 설정이다: {uri}")
        try:
            import httpx
        except ImportError as e:  # pragma: no cover - 설치 안내
            raise ImportError("원격 미디어를 받으려면 httpx가 필요하다") from e
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(uri)
            resp.raise_for_status()
            return resp.content

    # ------------------------------------------------------------------ 공개

    async def resolve(self, ref: MediaRef) -> MediaRef:
        """지문과 크기를 채운 참조를 돌려준다. 원본은 건드리지 않는다."""
        if self._local_path(ref.uri) is None and self.remote != "fetch":
            return ref
        data = await self._read(ref.uri)
        return ref.model_copy(
            update={
                "sha256": sha256_bytes(data),
                "meta": {**ref.meta, **probe(data), "bytes": len(data)},
            }
        )

    async def to_payload(self, ref: MediaRef) -> MediaPayload:
        """모델에 바로 넣을 수 있는 형태로 만든다."""
        if self._local_path(ref.uri) is None and self.remote != "fetch":
            # 원격 참조를 지원하는 프로바이더에게 URL 그대로 넘긴다.
            # 우리가 내용을 모르므로 지문은 URL이 대신한다 — 그만큼 캐시가 약해진다.
            return MediaPayload(
                mime=guess_mime(ref.uri),
                url=ref.uri,
                meta={**ref.meta, "remote": True},
            )

        raw = await self._read(ref.uri)
        source_sha = sha256_bytes(raw)

        cached = self._load_cache(source_sha)
        if cached is not None:
            data, mime, meta = cached
        else:
            data, mime, meta = await asyncio.to_thread(
                resize_to_max_edge,
                raw,
                self.max_edge,
                mime=guess_mime(ref.uri),
                quality=self.quality,
            )
            self._save_cache(source_sha, data, mime, meta)

        return MediaPayload(
            mime=mime,
            data=data,
            # 지문은 **실제로 모델에 가는 바이트**의 것이다. 리사이즈 설정이 바뀌면
            # 지문이 바뀌고, 캐시 열쇠도 따라 바뀌어야 맞다.
            sha256=sha256_bytes(data),
            meta={**ref.meta, **meta, "source_sha256": source_sha, "source_bytes": len(raw)},
        )

    def to_payload_sync(self, ref: MediaRef) -> MediaPayload:
        """async를 쓰지 않는 코드에서 부르는 통로.

        이미 이벤트 루프가 돌고 있으면 쓸 수 없다 — 그 경우엔 to_payload()를 쓴다.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.to_payload(ref))
        raise RuntimeError("이미 이벤트 루프 안이다. to_payload_sync 대신 to_payload()를 쓴다")

    @staticmethod
    def as_data_uri(payload: MediaPayload) -> str:
        """`data:image/jpeg;base64,...` — OpenAI 호환 API가 받는 형태."""
        if payload.url and payload.data is None:
            return payload.url
        encoded = base64.standard_b64encode(payload.data or b"").decode("ascii")
        return f"data:{payload.mime};base64,{encoded}"

    # ------------------------------------------------------------------ 캐시

    def _load_cache(self, source_sha: str) -> tuple[bytes, str, dict[str, Any]] | None:
        paths = self._cache_paths(source_sha)
        if paths is None:
            return None
        blob, meta_path = paths
        if not (blob.exists() and meta_path.exists()):
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            return blob.read_bytes(), meta.pop("mime", "image/jpeg"), meta
        except (OSError, ValueError):
            # 깨진 캐시 하나가 실행 전체를 죽이면 안 된다. 없는 셈 친다.
            return None

    def _save_cache(self, source_sha: str, data: bytes, mime: str, meta: dict[str, Any]) -> None:
        paths = self._cache_paths(source_sha)
        if paths is None:
            return
        blob, meta_path = paths
        try:
            blob.write_bytes(data)
            meta_path.write_text(
                json.dumps({**meta, "mime": mime}, ensure_ascii=False), encoding="utf-8"
            )
        except OSError as e:  # pragma: no cover - 디스크 문제
            log.warning("미디어 캐시 저장 실패: %s", e)
