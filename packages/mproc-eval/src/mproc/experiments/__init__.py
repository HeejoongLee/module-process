"""mproc.experiments — 실행 계획과 실행 루프.

`runner`를 직접 부르는 것이 허용된 예외 2개 중 하나다.
스윕(매트릭스 실행)은 M6. 지금은 단일 실행 루프만 있다.
"""

from mproc.experiments.pipeline import RunResult, run_pipeline

__all__ = ["run_pipeline", "RunResult"]
