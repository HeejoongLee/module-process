"""mproc.experiments — 실행 계획과 실행 루프.

`runner`를 직접 부르는 것이 허용된 예외 2개 중 하나다.
스윕(매트릭스 실행)은 M6. 지금은 단일 실행 루프와 요약 만들기가 있다.

`build_summary`가 여기 있는 이유: 게이트와 리포트는 서로도, 저장소도 import 할 수
없다(경계 계약). 둘이 함께 읽을 납작한 딕셔너리를 만들 자리가 필요했고,
이미 부품들을 이어 붙이는 이 층이 그 자리다.
"""

from mproc.experiments.pipeline import RunResult, run_pipeline
from mproc.experiments.summary import build_summary, case_passed, summary_from_manifest

__all__ = [
    "run_pipeline",
    "RunResult",
    "build_summary",
    "summary_from_manifest",
    "case_passed",
]
