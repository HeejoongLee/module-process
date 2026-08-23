"""mproc.cli — 명령줄 표면.

    mproc run <config>

CLI는 mproc-eval에만 있다. providers나 runner만 설치한 사용자는 CLI를 받지 않으며,
받을 이유도 없다.
"""

from mproc.cli.main import main

__all__ = ["main"]
