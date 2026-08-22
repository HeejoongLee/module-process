"""프로토콜 — 패키지 의존을 없애는 장치.

구현이 아니라 여기에 의존한다. `runner`는 `providers`를 import 하지 않고
`Provider` 프로토콜을 만족하는 객체를 생성자로 받는다. 이 한 수로 패키지 의존이 사라진다.

`async`인 것과 아닌 것: 실제 I/O가 있는 것만 async(`Provider`·`MediaStore`·`Scorer`).
데이터 로딩·파싱·집계는 동기로 유지해 테스트를 단순하게 만든다.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol, runtime_checkable

from mproc.core.types import (
    CaseRecord,
    Dataset,
    GateResult,
    MediaPayload,
    MediaRef,
    ModelRequest,
    ModelResponse,
    ParsedOutput,
    RunManifest,
    ScoreResult,
    TestCase,
    Usage,
)

__all__ = [
    "Provider",
    "MediaStore",
    "DatasetSource",
    "PromptRenderer",
    "Parser",
    "Scorer",
    "Aggregator",
    "ResultStore",
    "Reporter",
    "Gate",
]


@runtime_checkable
class Provider(Protocol):
    id: str

    async def generate(self, req: ModelRequest) -> ModelResponse: ...

    def estimate_cost(self, usage: Usage) -> float: ...


@runtime_checkable
class MediaStore(Protocol):
    async def resolve(self, ref: MediaRef) -> MediaRef: ...  # sha256/meta 채움

    async def to_payload(self, ref: MediaRef) -> MediaPayload: ...


@runtime_checkable
class DatasetSource(Protocol):
    def load(self) -> Dataset: ...


@runtime_checkable
class PromptRenderer(Protocol):
    version: str

    def render(self, case: TestCase) -> tuple[str | None, str]: ...  # (system, prompt)


@runtime_checkable
class Parser(Protocol):
    def parse(self, resp: ModelResponse) -> ParsedOutput: ...


@runtime_checkable
class Scorer(Protocol):
    name: str
    requires_reference: bool

    async def score(
        self, case: TestCase, parsed: ParsedOutput, resp: ModelResponse
    ) -> ScoreResult: ...


@runtime_checkable
class Aggregator(Protocol):
    def aggregate(self, records: Iterable[CaseRecord]) -> dict[str, Any]: ...


@runtime_checkable
class ResultStore(Protocol):
    def open_run(self, manifest: RunManifest) -> None: ...

    def append(self, record: CaseRecord) -> None: ...

    def completed_keys(self, run_id: str) -> set[str]: ...  # 재개용

    def close_run(self, totals: dict[str, Any]) -> None: ...


@runtime_checkable
class Reporter(Protocol):
    def render(self, run_ids: list[str], out_path: str) -> str: ...


@runtime_checkable
class Gate(Protocol):
    def evaluate(self, current: dict[str, Any], baseline: dict[str, Any]) -> GateResult: ...
