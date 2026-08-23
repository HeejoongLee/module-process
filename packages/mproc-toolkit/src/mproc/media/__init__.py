"""mproc.media — 이미지 로딩 · 리사이즈 · 인코딩 · 지문.

```python
# pip install mproc-toolkit[image]
from mproc.media import MediaLoader

loader = MediaLoader(max_edge=1568, cache_dir=".media")
payload = await loader.to_payload(ref)   # 리사이즈 + 인코딩 + sha256
```

**providers는 이 모듈을 모른다.** core.MediaPayload를 받을 뿐이다.
"""

from mproc.media.loader import MediaLoader
from mproc.media.transform import guess_mime, probe, resize_to_max_edge

__all__ = ["MediaLoader", "resize_to_max_edge", "probe", "guess_mime"]
