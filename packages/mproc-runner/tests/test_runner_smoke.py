"""runner 테스트는 providers 없이 전부 통과해야 한다.

core[testing]의 페이크만으로 돌린다 — 이것이 경계가 살아 있다는 증거다.
엔진 구현은 M1. 지금은 그 전제조건만 확인한다.
"""

import mproc.runner
from mproc.core import Provider
from mproc.core.testing import FakeProvider, make_request


def test_패키지가_import_된다():
    assert mproc.runner.__doc__


async def test_주입받을_프로바이더는_페이크로_충분하다():
    provider: Provider = FakeProvider(responses=["ok"])
    resp = await provider.generate(make_request(prompt="배치 잡"))
    assert resp.text == "ok"


def test_providers_패키지를_import_하지_않는다():
    import pathlib
    import re

    src = pathlib.Path(mproc.runner.__file__).parent
    for path in src.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(?:from|import)\s+mproc\.providers", text, re.M), path
