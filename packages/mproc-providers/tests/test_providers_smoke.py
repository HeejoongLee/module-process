"""providers 골격. 어댑터 구현은 M1(cloud) · M3(selfhosted·service)."""

import mproc.providers
import mproc.providers.cloud
import mproc.providers.selfhosted
import mproc.providers.service


def test_세_창구가_모두_자리를_잡았다():
    for mod in (
        mproc.providers.cloud,
        mproc.providers.selfhosted,
        mproc.providers.service,
    ):
        assert mod.__doc__


def test_media_모듈에_의존하지_않는다():
    """providers는 core.MediaPayload만 받는다 — 그것을 만드는 일은 media가 한다."""
    import pathlib
    import re

    src = pathlib.Path(mproc.providers.__file__).parent
    for path in src.rglob("*.py"):
        assert not re.search(
            r"^\s*(?:from|import)\s+mproc\.media", path.read_text(encoding="utf-8"), re.M
        ), path
