"""eval 골격. M2부터 채운다."""

import importlib

MODULES = [
    "datasets", "scorers", "aggregators", "storage", "reporting",
    "gates", "experiments", "config", "registry", "observability", "cli",
]


def test_모든_모듈이_자리를_잡았다():
    for name in MODULES:
        mod = importlib.import_module(f"mproc.{name}")
        assert mod.__doc__, name


def test_주변부는_아무도_의존하지_않는다():
    """config·registry·observability가 다른 모듈 시그니처에 등장하면 안 된다."""
    import pathlib
    import re

    root = pathlib.Path(importlib.import_module("mproc.datasets").__file__).parents[1]
    peripheral = ("config", "registry", "observability")
    for name in MODULES:
        if name in peripheral or name == "cli":
            continue
        for path in (root / name).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for p in peripheral:
                assert not re.search(rf"^\s*(?:from|import)\s+mproc\.{p}", text, re.M), path
