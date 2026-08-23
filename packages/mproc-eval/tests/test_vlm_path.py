"""VLM 경로 — 공정 2단계가 켜진다.

LLM과 VLM은 별도 파이프라인이 아니라 **`TestCase.media[]`의 유무 차이**다.
이 테스트는 그 한 칸이 켜졌을 때 실제로 무슨 일이 일어나는지 확인한다.
"""

import json

import pytest
from mproc.core import RunManifest
from mproc.core.testing import FakeProvider
from mproc.datasets import JsonlDataset
from mproc.experiments import run_pipeline
from mproc.parsers import JsonParser
from mproc.prompts import PromptTemplate
from mproc.runner import Engine, RetryPolicy
from mproc.scorers import ExactMatch
from mproc.storage import JsonlStore, utcnow

pytest.importorskip("PIL.Image", reason="pillow가 없으면 이미지 경로를 시험할 수 없다")


def make_receipt_image(path, size=(2400, 3200)):
    from PIL import Image

    im = Image.new("RGB", size, (245, 245, 240))
    for x in range(0, size[0], 5):
        for y in range(0, size[1], 9):
            im.putpixel((x, y), ((x * 7) % 256, (y * 3) % 256, (x * y) % 256))
    im.save(path, format="JPEG", quality=95)
    return path


@pytest.fixture
def vlm_dataset(tmp_path):
    """이미지 3장 + 정답. 텍스트도 함께 넣어 페이크가 답할 수 있게 한다."""
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    cases = []
    for i in range(1, 4):
        image = make_receipt_image(media_dir / f"r{i}.jpg")
        cases.append(
            {
                "id": f"receipt_vlm_{i}",
                "media": [{"kind": "image", "uri": str(image)}],
                "inputs": {"hint": f"영수증 {i}"},
                "expected": {"total": 1000 * i},
                "tags": ["vlm", "선명"],
            }
        )
    path = tmp_path / "vlm.jsonl"
    path.write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8"
    )
    return JsonlDataset(path, version="v1", name="vlm_golden").load()


def loader(tmp_path, max_edge=1568):
    from mproc.media import MediaLoader

    return MediaLoader(max_edge=max_edge, cache_dir=tmp_path / ".media")


async def run(tmp_path, dataset, media_store, provider=None):
    provider = provider or FakeProvider(
        respond=lambda req: json.dumps({"total": 1000 * int(req.case_id[-1])})
    )
    store = JsonlStore(root=tmp_path / "runs")
    engine = Engine(provider=provider, retry=RetryPolicy(max_attempts=1))
    result = await run_pipeline(
        dataset=dataset,
        renderer=PromptTemplate("{{ hint }}의 총액을 JSON으로", version="vlm/v1"),
        engine=engine,
        store=store,
        manifest=RunManifest(run_id=store.run_id, name="vlm", started_at=utcnow()),
        parser=JsonParser(),
        scorers=[ExactMatch()],
        media_store=media_store,
    )
    return result, store, provider


async def test_이미지가_붙어서_모델까지_간다(tmp_path, vlm_dataset):
    result, _, provider = await run(tmp_path, vlm_dataset, loader(tmp_path))

    assert result.records == 3
    assert result.scores["exact_match"] == 1.0

    sent = provider.calls[0]
    assert len(sent.media) == 1
    payload = sent.media[0]
    assert payload.mime == "image/jpeg"
    assert payload.data, "바이트가 실려 있어야 한다"
    assert payload.sha256, "지문이 캐시 열쇠에 들어간다"


async def test_긴_변이_상한까지_줄어든_채로_간다(tmp_path, vlm_dataset):
    """원본을 그대로 보내면 이미지 토큰이 4배가 된다."""
    _, _, provider = await run(tmp_path, vlm_dataset, loader(tmp_path, max_edge=1568))
    payload = provider.calls[0].media[0]

    assert max(payload.meta["width"], payload.meta["height"]) == 1568
    assert payload.meta["source_height"] == 3200
    assert len(payload.data) < payload.meta["source_bytes"]


async def test_이미지가_바뀌면_캐시_열쇠가_바뀐다(tmp_path, vlm_dataset):
    """파일명이 아니라 내용의 지문으로 판단한다."""
    store = JsonlStore(root=tmp_path / "runs")
    engine = Engine(provider=FakeProvider(), retry=RetryPolicy(max_attempts=1))

    small = loader(tmp_path, max_edge=800)
    big = loader(tmp_path, max_edge=1568)

    case = vlm_dataset.cases[0]
    renderer = PromptTemplate("{{ hint }}", version="vlm/v1")

    async def key_with(media_store):
        from mproc.core import ModelRequest

        system, prompt = renderer.render(case)
        payload = await media_store.to_payload(case.media[0])
        return engine.cache_key_for(
            ModelRequest(prompt=prompt, system=system, media=[payload], case_id=case.id)
        )

    assert await key_with(small) != await key_with(big)
    assert await key_with(big) == await key_with(big)
    store  # noqa: B018 - 저장소는 이 테스트에서 쓰지 않는다


async def test_media_store가_없으면_시끄럽게_실패한다(tmp_path, vlm_dataset):
    """조용히 이미지를 빼고 보내면 '왜 정확도가 낮지?'로 며칠을 태운다."""
    with pytest.raises(ValueError) as e:
        await run(tmp_path, vlm_dataset, None)
    assert "media_store" in str(e.value)


async def test_레코드에_이미지_정보가_남는다(tmp_path, vlm_dataset):
    _, store, _ = await run(tmp_path, vlm_dataset, loader(tmp_path))
    record = next(iter(store.load_records()))

    payload = record.request.media[0]
    assert payload.sha256
    assert payload.meta["resized"] is True
    assert "vlm" in record.tags

    # 바이트는 기록에 넣지 않는다. 500건이면 results.jsonl이 수백 MB가 된다.
    assert payload.data is None
    assert payload.meta["stored_bytes"] > 0, "얼마짜리였는지는 남는다"

    line = store.results_path().read_text(encoding="utf-8").splitlines()[0]
    assert len(line) < 4000, f"한 줄이 {len(line)}자다 - 이미지가 실려 들어갔다"


async def test_텍스트_케이스는_이_단계를_통째로_건너뛴다(tmp_path):
    """media[]가 비어 있으면 media_store가 없어도 된다 — 같은 파이프라인이다."""
    path = tmp_path / "text.jsonl"
    path.write_text(
        json.dumps({"id": "t1", "inputs": {"hint": "1"}, "expected": {"total": 1000}},
                   ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    dataset = JsonlDataset(path, version="v1", name="text").load()
    result, _, provider = await run(tmp_path, dataset, media_store=None)

    assert result.records == 1
    assert provider.calls[0].media == []
