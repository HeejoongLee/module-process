"""표를 줄 맞춰 그리기 위한 최소한의 도구.

한글은 터미널에서 두 칸을 차지한다. `f"{'지표':<10}"`는 글자 수로 세기 때문에
한글이 섞인 표는 반드시 어긋난다. 여기서 실제 폭으로 센다.
"""

from __future__ import annotations

from unicodedata import east_asian_width

__all__ = ["width", "pad", "table"]


def width(text: str) -> int:
    """터미널에서 차지하는 칸 수."""
    return sum(2 if east_asian_width(ch) in "WF" else 1 for ch in text)


def pad(text: str, size: int, *, right: bool = False) -> str:
    space = " " * max(0, size - width(text))
    return space + text if right else text + space


def table(headers: list[str], rows: list[list[str]], *, right: set[int] | None = None) -> str:
    """헤더 + 행들 -> 줄 맞춘 표. 열 폭은 내용에 맞춰 잡는다."""
    right = right or set()
    columns = list(zip(headers, *rows, strict=True)) if rows else [(h,) for h in headers]
    sizes = [max(width(str(cell)) for cell in column) for column in columns]

    def line(cells: list[str]) -> str:
        return "  ".join(
            pad(str(cell), sizes[i], right=i in right) for i, cell in enumerate(cells)
        ).rstrip()

    out = [line(headers), "  ".join("-" * s for s in sizes)]
    out += [line(row) for row in rows]
    return "\n".join(out)
