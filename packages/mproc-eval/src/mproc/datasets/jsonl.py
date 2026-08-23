"""JSONL 데이터셋 — 한 줄에 케이스 하나.

`grep`으로 찾을 수 있고, 500번째 줄만 고쳐도 나머지에 영향이 없다.

로딩할 때 **거절하는 것들**이 있다. 나중에 조용히 틀린 결과를 내는 것보다,
지금 시끄럽게 실패하는 편이 낫기 때문이다.

- `version`이 없으면 거절한다 — 베이스라인 비교의 전제 조건이다(D4)
- `id`가 겹치면 거절한다 — "142번 케이스가 깨졌다"를 말할 수 없게 된다
- `id`가 순수한 행 번호면 경고한다 — 한 줄 지우면 전부 밀려서 어제와 비교가 불가능해진다
"""

from __future__ import annotations

import json
import logging
import os
import random
from pathlib import Path
from typing import Any

from mproc.core import ContractViolation, Dataset, TestCase

__all__ = ["JsonlDataset", "sample", "filter_by_tags", "split"]

log = logging.getLogger("mproc.datasets")


class JsonlDataset:
    """`core.DatasetSource` 프로토콜 구현.

    Args:
        path: JSONL 파일. 한 줄에 `TestCase` 하나.
        version: 데이터셋 버전. **필수.** 파일 옆의 `<이름>.meta.json`에 적어 두어도 된다.
        name: 생략하면 파일 이름에서 딴다.
        strict: True면 한 줄이라도 형식이 어긋나면 거절한다.
            False면 그 줄만 건너뛰고 경고를 남긴다.

    사이드카 파일 예 (`golden_v4.meta.json`):

        {"name": "receipt_golden", "version": "v4", "note": "사람이 정답 확인 완료"}
    """

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        version: str | None = None,
        name: str | None = None,
        strict: bool = True,
    ) -> None:
        self.path = Path(path)
        self.strict = strict
        meta = self._read_sidecar()
        self.name = name or meta.get("name") or self.path.stem
        self.version = version or meta.get("version") or ""
        if not self.version:
            raise ContractViolation(
                f"{self.path}의 dataset version이 없다. "
                "version= 인자로 주거나 사이드카(.meta.json)에 적어라 — "
                "버전 없이는 베이스라인 비교를 할 수 없다"
            )

    def _read_sidecar(self) -> dict[str, Any]:
        side = self.path.with_suffix(self.path.suffix + ".meta.json")
        if not side.exists():
            side = self.path.with_suffix(".meta.json")
        if side.exists():
            return json.loads(side.read_text(encoding="utf-8"))
        return {}

    def load(self) -> Dataset:
        if not self.path.exists():
            raise FileNotFoundError(f"데이터셋이 없다: {self.path}")

        cases: list[TestCase] = []
        seen: set[str] = set()
        numeric_ids = 0

        with self.path.open(encoding="utf-8") as f:
            for lineno, line in enumerate(f, start=1):
                line = line.strip()
                if not line or line.startswith("//"):
                    continue
                try:
                    case = TestCase.model_validate_json(line)
                except ValueError as e:
                    if self.strict:
                        raise ContractViolation(f"{self.path}:{lineno} 형식 오류: {e}") from e
                    log.warning("%s:%d 건너뜀 — %s", self.path, lineno, e)
                    continue

                if case.id in seen:
                    raise ContractViolation(
                        f"{self.path}:{lineno} id가 겹친다: {case.id!r} — "
                        "케이스를 지목할 수 없게 된다"
                    )
                seen.add(case.id)
                if case.id.isdigit():
                    numeric_ids += 1
                cases.append(case)

        if numeric_ids:
            log.warning(
                "%s: id가 순수 숫자인 케이스 %d개. 행 번호를 id로 쓰면 "
                "한 줄만 지워도 어제와 비교가 불가능해진다",
                self.path,
                numeric_ids,
            )
        if not cases:
            raise ContractViolation(f"{self.path}에 케이스가 없다")

        return Dataset(name=self.name, version=self.version, cases=cases)


def sample(dataset: Dataset, n: int, *, seed: int | None = None) -> Dataset:
    """앞에서 n개를 자르지 않고 **골고루** 뽑는다.

    앞부분만 자르면 데이터셋이 정렬되어 있을 때 한쪽으로 치우친 표본이 된다.
    같은 seed면 같은 표본이 나온다 — 실행 간 비교의 전제다.
    """
    if n >= len(dataset.cases):
        return dataset
    picked = random.Random(seed).sample(dataset.cases, n)
    picked.sort(key=lambda c: dataset.cases.index(c))
    return dataset.model_copy(update={"cases": picked})


def filter_by_tags(dataset: Dataset, tags: list[str], *, mode: str = "any") -> Dataset:
    """태그로 골라낸다. 슬라이스만 다시 돌려볼 때 쓴다."""
    want = set(tags)
    if mode == "all":
        keep = [c for c in dataset.cases if want <= set(c.tags)]
    else:
        keep = [c for c in dataset.cases if want & set(c.tags)]
    return dataset.model_copy(update={"cases": keep})


def split(dataset: Dataset, ratio: float, *, seed: int | None = None) -> tuple[Dataset, Dataset]:
    """둘로 나눈다. 홀드아웃 세트를 떼어낼 때 쓴다."""
    if not 0 < ratio < 1:
        raise ValueError("ratio는 0과 1 사이여야 한다")
    cases = list(dataset.cases)
    random.Random(seed).shuffle(cases)
    cut = int(len(cases) * ratio)
    return (
        dataset.model_copy(update={"cases": cases[:cut]}),
        dataset.model_copy(update={"cases": cases[cut:]}),
    )
