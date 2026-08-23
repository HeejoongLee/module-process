"""mproc.providers.selfhosted — 우리 서버에서 돌리는 모델.

vLLM · TGI · LM Studio · Ollama는 대부분 OpenAI 호환 API를 노출한다.
그래서 어댑터 1개로 넷을 덮는다.
"""

from mproc.providers.selfhosted.openai_compat import OllamaProvider, OpenAICompatProvider

__all__ = ["OpenAICompatProvider", "OllamaProvider"]
