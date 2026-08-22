"""mproc-core — 5개 배포 패키지가 공유하는 유일한 의존.

타입 · 프로토콜 · 예외 · 해시 규칙 · 페이크만 들어간다. 로직은 들어가지 않는다.
로직이 들어가는 순간 core가 프레임워크가 되고, "떼어 쓸 수 있다"가 거짓이 된다.
"""

from mproc.core.errors import (
    AuthError,
    BudgetExceeded,
    ContractViolation,
    MprocError,
    ProviderError,
    RateLimitError,
    TimeoutError,
    TransientError,
)
from mproc.core.hashing import cache_key, config_hash, sha256_bytes, sha256_text
from mproc.core.protocols import (
    Aggregator,
    DatasetSource,
    Gate,
    MediaStore,
    Parser,
    PromptRenderer,
    Provider,
    Reporter,
    ResultStore,
    Scorer,
)
from mproc.core.types import (
    CaseRecord,
    Dataset,
    GateResult,
    GateViolation,
    GenParams,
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

__version__ = "0.1.0.dev0"

__all__ = [
    "__version__",
    # types
    "MediaPayload", "MediaRef", "GenParams", "ModelRequest", "Usage", "ModelResponse",
    "TestCase", "Dataset", "ParsedOutput", "ScoreResult", "CaseRecord", "RunManifest",
    "GateViolation", "GateResult",
    # protocols
    "Provider", "MediaStore", "DatasetSource", "PromptRenderer", "Parser",
    "Scorer", "Aggregator", "ResultStore", "Reporter", "Gate",
    # errors
    "MprocError", "ProviderError", "TransientError", "RateLimitError",
    "TimeoutError", "AuthError", "BudgetExceeded", "ContractViolation",
    # hashing
    "cache_key", "config_hash", "sha256_bytes", "sha256_text",
]
