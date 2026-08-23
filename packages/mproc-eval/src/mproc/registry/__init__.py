"""mproc.registry — 이름 → 구현 매핑. 선택적 편의 기능이다.

클래스를 직접 import 해서 쓰는 길이 기본이고, 이건 설정 파일을 위한 편의다.
"""

from mproc.registry.registry import (
    build_dataset_source,
    build_media_store,
    build_parser,
    build_provider,
    build_renderer,
    build_scorers,
)

__all__ = [
    "build_dataset_source",
    "build_media_store",
    "build_provider",
    "build_renderer",
    "build_parser",
    "build_scorers",
]
