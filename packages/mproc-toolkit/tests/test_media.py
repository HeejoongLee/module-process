"""이미지 전처리 — 여기서 비용의 4배 차이가 갈린다."""

import io

import pytest
from mproc.core import MediaRef, MediaStore, sha256_bytes
from mproc.media import MediaLoader, resize_to_max_edge

PIL = pytest.importorskip("PIL.Image", reason="pillow가 없으면 리사이즈를 시험할 수 없다")


def make_image(tmp_path, name="r0142.jpg", size=(2400, 3200), fmt="JPEG"):
    from PIL import Image

    im = Image.new("RGB", size, (200, 180, 160))
    # 단색이면 압축이 너무 잘 돼서 크기 비교가 무의미해진다. 무늬를 넣는다.
    for x in range(0, size[0], 7):
        for y in range(0, size[1], 11):
            im.putpixel((x, y), ((x * 3) % 256, (y * 5) % 256, (x + y) % 256))
    path = tmp_path / name
    im.save(path, format=fmt, quality=95)
    return path


# --------------------------------------------------------------------- 변환


def test_긴_변을_상한까지_줄인다(tmp_path):
    data = make_image(tmp_path, size=(3024, 4032)).read_bytes()
    out, mime, meta = resize_to_max_edge(data, 1568)

    assert meta["resized"] is True
    assert max(meta["width"], meta["height"]) == 1568
    assert meta["source_height"] == 4032
    assert mime == "image/jpeg"
    assert len(out) < len(data)


def test_이미_작으면_원본_그대로_돌려준다(tmp_path):
    """다시 인코딩하면 화질만 잃고 지문이 바뀌어 캐시가 통째로 빗나간다."""
    data = make_image(tmp_path, size=(800, 600)).read_bytes()
    out, _, meta = resize_to_max_edge(data, 1568)

    assert out == data
    assert "resized" not in meta
    assert meta["width"] == 800


def test_상한이_없으면_pillow도_필요_없다(tmp_path):
    data = make_image(tmp_path).read_bytes()
    out, mime, meta = resize_to_max_edge(data, None, mime="image/png")
    assert out is data and mime == "image/png" and meta == {}


def test_png_투명도는_JPEG로_눕힌다(tmp_path):
    from PIL import Image

    im = Image.new("RGBA", (2000, 2000), (255, 0, 0, 128))
    buffer = io.BytesIO()
    im.save(buffer, format="PNG")

    out, mime, meta = resize_to_max_edge(buffer.getvalue(), 500, mime="image/png")
    assert mime == "image/jpeg" and meta["resized"]
    with Image.open(io.BytesIO(out)) as result:
        assert result.mode == "RGB"


# --------------------------------------------------------------------- 로더


async def test_참조를_페이로드로_바꾼다(tmp_path):
    path = make_image(tmp_path, size=(3024, 4032))
    loader = MediaLoader(max_edge=1568)
    payload = await loader.to_payload(MediaRef(uri=str(path)))

    assert payload.mime == "image/jpeg"
    assert payload.data and payload.sha256
    assert payload.meta["width"] <= 1568 and payload.meta["height"] <= 1568
    assert payload.meta["source_height"] == 4032
    assert payload.meta["source_bytes"] > len(payload.data)


async def test_지문은_실제로_모델에_가는_바이트의_것이다(tmp_path):
    """리사이즈 설정이 바뀌면 지문이 바뀌고, 캐시 열쇠도 따라 바뀌어야 맞다."""
    path = make_image(tmp_path, size=(2400, 2400))
    big = await MediaLoader(max_edge=2000).to_payload(MediaRef(uri=str(path)))
    small = await MediaLoader(max_edge=800).to_payload(MediaRef(uri=str(path)))

    assert big.sha256 != small.sha256
    assert big.sha256 == sha256_bytes(big.data)
    assert big.meta["source_sha256"] == small.meta["source_sha256"], "원본 지문은 같다"


async def test_file_스킴도_평범한_경로도_읽는다(tmp_path):
    path = make_image(tmp_path, size=(400, 400))
    loader = MediaLoader(max_edge=None)
    a = await loader.to_payload(MediaRef(uri=str(path)))
    b = await loader.to_payload(MediaRef(uri=path.as_uri()))
    assert a.sha256 == b.sha256


async def test_없는_파일은_시끄럽게_실패한다(tmp_path):
    with pytest.raises(FileNotFoundError):
        await MediaLoader().to_payload(MediaRef(uri=str(tmp_path / "없다.jpg")))


async def test_리사이즈_결과를_캐시한다(tmp_path):
    """같은 이미지를 500번 줄이지 않는다."""
    path = make_image(tmp_path, size=(2400, 2400))
    cache = tmp_path / "media-cache"

    first = await MediaLoader(max_edge=800, cache_dir=cache).to_payload(MediaRef(uri=str(path)))
    files = list(cache.iterdir())
    assert files, "캐시 파일이 생겨야 한다"

    second = await MediaLoader(max_edge=800, cache_dir=cache).to_payload(MediaRef(uri=str(path)))
    assert second.data == first.data
    assert second.sha256 == first.sha256
    assert list(cache.iterdir()) == files, "새로 만들지 않았다"


async def test_깨진_캐시는_없는_셈_친다(tmp_path):
    path = make_image(tmp_path, size=(2400, 2400))
    cache = tmp_path / "c"
    loader = MediaLoader(max_edge=800, cache_dir=cache)
    ok = await loader.to_payload(MediaRef(uri=str(path)))

    for f in cache.iterdir():
        f.write_bytes("깨진 내용".encode())
    again = await loader.to_payload(MediaRef(uri=str(path)))
    assert again.sha256 == ok.sha256


async def test_원격은_기본적으로_내려받지_않는다():
    """URL을 지원하는 프로바이더에게 그대로 넘긴다. 그만큼 캐시는 약해진다."""
    payload = await MediaLoader().to_payload(MediaRef(uri="https://e.com/a.png"))
    assert payload.url == "https://e.com/a.png"
    assert payload.data is None
    assert payload.meta["remote"] is True
    assert payload.mime == "image/png"


async def test_지문과_크기를_채운_참조(tmp_path):
    path = make_image(tmp_path, size=(1000, 500))
    resolved = await MediaLoader().resolve(MediaRef(uri=str(path)))
    assert resolved.sha256
    assert resolved.meta["width"] == 1000
    assert resolved.meta["bytes"] > 0


def test_MediaStore_프로토콜을_만족한다():
    assert isinstance(MediaLoader(), MediaStore)


async def test_data_uri로_바꾼다(tmp_path):
    path = make_image(tmp_path, size=(100, 100))
    payload = await MediaLoader(max_edge=None).to_payload(MediaRef(uri=str(path)))
    uri = MediaLoader.as_data_uri(payload)
    assert uri.startswith("data:image/jpeg;base64,")


def test_동기_통로(tmp_path):
    path = make_image(tmp_path, size=(200, 200))
    payload = MediaLoader(max_edge=None).to_payload_sync(MediaRef(uri=str(path)))
    assert payload.data
