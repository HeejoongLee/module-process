"""mproc.prompts — 템플릿 · 변수 바인딩 · 버전 태그.

프롬프트를 코드에 박아두면 버전 비교와 원인 추적이 불가능해진다.
그래서 파일로 두고 버전 태그를 붙이며, 그 태그는 결과 기록에 그대로 저장된다.
"""

from mproc.prompts.renderer import PromptTemplate

__all__ = ["PromptTemplate"]
