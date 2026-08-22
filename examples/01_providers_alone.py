"""providers 단독 — 통합 LLM/VLM 클라이언트.

    pip install mproc-providers[anthropic]
    python examples/01_providers_alone.py

설정 파일도, 레지스트리도, 데이터셋도 필요 없다.
`mproc-runner`나 `mproc-eval`이 설치되어 있지 않아도 돈다.

ANTHROPIC_API_KEY가 있으면 진짜로 부르고, 없으면 스텁 클라이언트로 같은 경로를 돈다.
스텁을 꽂을 수 있다는 것 자체가 이 어댑터가 SDK에 얽혀 있지 않다는 증거다.
"""

import asyncio
import sys

if hasattr(sys.stdout, "reconfigure"):
    # 한국어 Windows 콘솔은 cp949다. 출력할 수 없는 글자 하나 때문에
    # 예제가 UnicodeEncodeError로 죽는 일을 막는다.
    sys.stdout.reconfigure(errors="replace")
import os

from mproc.core import GenParams, ModelRequest
from mproc.providers.cloud import AnthropicProvider

MODEL = "claude-sonnet-5"


def stub_client():
    """API 키가 없을 때 쓰는 가짜 창구. 응답 모양은 SDK와 같다."""
    from types import SimpleNamespace

    class Messages:
        async def create(self, **kwargs):
            print(f"   (스텁 호출: model={kwargs['model']}, max_tokens={kwargs['max_tokens']})")
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="세 줄 요약: ...")],
                usage=SimpleNamespace(input_tokens=1_847, output_tokens=142),
                stop_reason="end_turn",
            )

    return SimpleNamespace(messages=Messages(), api_key="sk-ant-stub000")


async def main() -> None:
    live = bool(os.environ.get("ANTHROPIC_API_KEY"))
    print(f"[1] providers 단독 - {'실제 API 호출' if live else '스텁 (키 없음)'}")

    p = AnthropicProvider(model=MODEL, client=None if live else stub_client())

    r = await p.generate(
        ModelRequest(
            prompt="요약해줘: 이 시스템은 LLM/VLM의 정확도가 조용히 나빠지는 것을 잡아낸다.",
            params=GenParams(temperature=0, max_tokens=256),
        )
    )

    print(f"   응답      {r.text[:60]}")
    print(f"   토큰      입력 {r.usage.input_tokens} / 출력 {r.usage.output_tokens}")
    print(f"   비용      ${r.cost_usd:.6f}")
    print(f"   지연      {r.latency_ms}ms")
    print(f"   종료이유  {r.finish_reason}")
    if "dropped_params" in r.provider_meta:
        # 최신 모델은 temperature를 받지 않는다. 무엇을 뺐는지 남긴다.
        print(f"   제외됨    {r.provider_meta['dropped_params']} ({MODEL}이 받지 않는 파라미터)")

    assert r.text and r.latency_ms >= 0
    print("   [ok] providers만 설치된 환경에서 동작")


if __name__ == "__main__":
    asyncio.run(main())
