"""mproc.providers.service — 우리 서비스 API.

모델이 아니라 **제품 전체**를 블랙박스로 본다. 전처리·후처리·필터까지 포함해서.
"""

from mproc.providers.service.http_endpoint import HttpEndpointProvider

__all__ = ["HttpEndpointProvider"]
