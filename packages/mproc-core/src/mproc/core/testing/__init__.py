"""`mproc-core[testing]` — 페이크와 픽스처 빌더.

추가 런타임 의존이 없다. pytest도 필요 없다.
"""

from mproc.core.testing.fakes import FakeProvider, make_case, make_request, make_response

__all__ = ["FakeProvider", "make_case", "make_request", "make_response"]
