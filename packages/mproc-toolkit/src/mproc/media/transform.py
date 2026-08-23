"""이미지 변환 — 리사이즈와 인코딩.

**여기가 비용의 4배 차이가 갈리는 곳이다.**

3024×4032 영수증을 그대로 보내면 이미지 토큰이 1,600 → 6,400으로 뛴다.
500건이면 입력 비용만 $2.93 → $10.7. 총액이 3배가 된다.
그런데 영수증 글자를 읽는 데는 긴 변 1568px이면 충분하다.

pillow는 선택 의존이다(`mproc-toolkit[image]`). 리사이즈가 필요한 순간에만 부른다 —
`max_edge=None`이면 원본을 그대로 흘려보내므로 pillow 없이도 동작한다.
"""

from __future__ import annotations

import io
import mimetypes
from typing import Any

__all__ = ["resize_to_max_edge", "guess_mime", "probe"]

_JPEG_MIMES = {"image/jpeg", "image/jpg"}


def guess_mime(uri: str, default: str = "image/jpeg") -> str:
    mime, _ = mimetypes.guess_type(uri)
    return mime or default


def _pillow() -> Any:
    try:
        from PIL import Image
    except ImportError as e:  # pragma: no cover - 설치 안내
        raise ImportError(
            "pillow가 없다. pip install 'mproc-toolkit[image]' — "
            "리사이즈 없이 원본을 보내려면 max_edge=None으로 두면 된다"
        ) from e
    return Image


def probe(data: bytes) -> dict[str, Any]:
    """이미지를 열지 않고 크기만 본다. pillow가 없으면 빈 정보를 준다."""
    try:
        Image = _pillow()
    except ImportError:
        return {}
    with Image.open(io.BytesIO(data)) as im:
        return {"width": im.width, "height": im.height, "format": im.format}


def resize_to_max_edge(
    data: bytes,
    max_edge: int | None,
    *,
    mime: str = "image/jpeg",
    quality: int = 85,
) -> tuple[bytes, str, dict[str, Any]]:
    """긴 변을 `max_edge`로 줄인다.

    Returns:
        (바이트, mime, meta) — meta에는 width/height와, 줄였다면 원본 크기가 들어간다.

    **이미 작으면 원본을 그대로 돌려준다.** 다시 인코딩하면 화질만 잃고
    지문(sha256)이 바뀌어 캐시가 통째로 빗나간다.
    """
    if max_edge is None:
        return data, mime, {}

    Image = _pillow()
    with Image.open(io.BytesIO(data)) as im:
        width, height = im.width, im.height
        meta: dict[str, Any] = {"width": width, "height": height}

        longest = max(width, height)
        if longest <= max_edge:
            return data, mime, meta

        scale = max_edge / longest
        new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        resized = im.convert("RGB") if im.mode not in ("RGB", "L") else im.copy()
        resized = resized.resize(new_size, Image.LANCZOS)

    out_mime = mime if mime in _JPEG_MIMES else "image/jpeg"
    buffer = io.BytesIO()
    resized.save(buffer, format="JPEG", quality=quality, optimize=True)
    resized.close()

    return (
        buffer.getvalue(),
        out_mime,
        {
            "width": new_size[0],
            "height": new_size[1],
            "source_width": width,
            "source_height": height,
            "resized": True,
        },
    )
