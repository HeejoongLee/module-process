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
    """모델 호출 중 생긴 문제.

    Args:
        status_code: HTTP 상태 코드를 알면 채운다. 재시도 판단의 기본 기준은
            `TransientError`인지 여부지만, 정책을 상태 코드로 적고 싶은 사람도 있다
            (`RetryPolicy(retry_on=(429, 500, 502, 503, 504))`). 그 문을 열어 두는 필드다.
    """

    def __init__(self, *args: object, status_code: int | None = None) -> None:
        super().__init__(*args)
        self.status_code = status_code


class TransientError(ProviderError):
    """재시도 대상 표식. 이 클래스인지 아닌지가 재시도의 유일한 기준이다."""


class RateLimitError(TransientError):
    """429. 기다렸다 다시 시도한다.

    상태 코드를 주지 않아도 429가 붙는다. 클래스 자체가 그 상황이기 때문이다 —
    `RetryPolicy(retry_on=(429, ...))`처럼 코드로 적은 정책이 이 예외를 놓치면 안 된다.
    """

    def __init__(self, *args: object, status_code: int | None = 429) -> None:
        super().__init__(*args, status_code=status_code)


class TimeoutError(TransientError, builtins.TimeoutError):  # noqa: A001
    """응답 없음. 다시 시도한다.

    내장 `TimeoutError`도 함께 상속한다 —
    `except TimeoutError`로 잡는 기존 코드가 이 예외도 잡게 하기 위해서다.
    """

    def __init__(self, *args: object, status_code: int | None = 408) -> None:
        super().__init__(*args, status_code=status_code)


class AuthError(ProviderError):
    """401/403. 다시 시도해도 똑같이 실패하므로 즉시 포기하고 기록만 남긴다."""

    def __init__(self, *args: object, status_code: int | None = 401) -> None:
        super().__init__(*args, status_code=status_code)


class BudgetExceeded(MprocError):
    """예산 상한 도달. 지금까지의 결과는 저장하고 멈춘다."""


class ContractViolation(MprocError):
    """계약 위반. dataset_version 불일치 등 — 비교 자체를 거부해야 하는 상황."""
