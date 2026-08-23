"""mproc.config — YAML → 생성자 인자 번역기. 주변부다.

다른 모듈은 config의 존재를 모른다. 모듈 시그니처에 Config 타입이 등장하면 반려다.
"""

from mproc.config.loader import Config, RunConfig, load_config, substitute_env

__all__ = ["Config", "RunConfig", "load_config", "substitute_env"]
