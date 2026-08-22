"""core는 아무것도 import 하지 않는다.

import-linter가 CI에서 같은 것을 검사하지만, 이 테스트는 도구 없이도 돈다.
"""

import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "mproc" / "core"
PATTERN = re.compile(r"^\s*(?:from|import)\s+mproc\.(?!core\b)(\w+)", re.MULTILINE)


def test_core는_다른_mproc_모듈을_import_하지_않는다():
    offenders = {}
    for path in SRC.rglob("*.py"):
        found = PATTERN.findall(path.read_text(encoding="utf-8"))
        if found:
            offenders[path.name] = found
    assert not offenders, f"core가 다른 모듈을 import 했다: {offenders}"


def test_런타임_의존은_pydantic_하나다():
    third_party = set()
    for path in SRC.rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*(?:from|import)\s+([A-Za-z_][\w.]*)", line)
            if not m:
                continue
            top = m.group(1).split(".")[0]
            if top not in {"mproc", "__future__"} and not _is_stdlib(top):
                third_party.add(top)
    assert third_party <= {"pydantic"}, f"허용되지 않은 의존: {third_party}"


def _is_stdlib(name: str) -> bool:
    import sys

    return name in sys.stdlib_module_names
