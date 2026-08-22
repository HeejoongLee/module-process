"""toolkit의 세 부품은 한 배포에 있지만 서로를 import 하지 않는다."""

import pathlib
import re

import mproc.media
import mproc.parsers
import mproc.prompts

SIBLINGS = {"media": ("prompts", "parsers"), "prompts": ("media", "parsers"),
            "parsers": ("media", "prompts")}


def test_세_부품이_자리를_잡았다():
    assert mproc.media.__doc__ and mproc.prompts.__doc__ and mproc.parsers.__doc__


def test_형제를_import_하지_않는다():
    mods = {"media": mproc.media, "prompts": mproc.prompts, "parsers": mproc.parsers}
    for name, mod in mods.items():
        src = pathlib.Path(mod.__file__).parent
        for path in src.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for sib in SIBLINGS[name]:
                assert not re.search(rf"^\s*(?:from|import)\s+mproc\.{sib}", text, re.M), path
