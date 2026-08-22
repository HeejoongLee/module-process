"""예외.

`runner`의 재시도 판단은 예외가 `TransientError`인지만 본다 — 프로바이더별 코드를 모른다.
각 패키지는 자기 예외를 `MprocError` 하위에서 파생시킨다.
"""

from __future__ import annotations

import builtins

__all__ = [
    "MprocError",
    "ProviderError",
    "TransientError",
    "RateLimitError",
    "TimeoutError",
    "AuthError",
    "BudgetExceeded",
    "ContractViolation",
]


class MprocError(Exception):
    """이 프로젝트가 던지는 모든 예외의 뿌리."""


class ProviderError(MprocError):
    """모델 호출 중 생긴 문제."""


class TransientError(ProviderError):
    """재시도 대상 표식. 이 클래스인지 아닌지가 재시도의 유일한 기준이다."""


class RateLimitError(TransientError):
    """429. 기다렸다 다시 시도한다."""


class TimeoutError(TransientError, builtins.TimeoutError):  # noqa: A001
    """응답 없음. 다시 시도한다.

    내장 `TimeoutError`도 함께 상속한다 —
    `except TimeoutError`로 잡는 기존 코드가 이 예외도 잡게 하기 위해서다.
    """


class AuthError(ProviderError):
    """401/403. 다시 시도해도 똑같이 실패하므로 즉시 포기하고 기록만 남긴다."""


class BudgetExceeded(MprocError):
    """예산 상한 도달. 지금까지의 결과는 저장하고 멈춘다."""


class ContractViolation(MprocError):
    """계약 위반. dataset_version 불일치 등 — 비교 자체를 거부해야 하는 상황."""
