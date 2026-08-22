# mproc-providers

비용·지연 계측이 붙은 통합 LLM/VLM 클라이언트. **평가 시스템 없이 단독으로 쓴다.**

```bash
pip install mproc-providers[anthropic]
```

```python
from mproc.core import ModelRequest, GenParams
from mproc.providers.cloud import AnthropicProvider

p = AnthropicProvider(model="claude-sonnet-5", api_key=...)
r = await p.generate(ModelRequest(prompt="요약해줘: ...", params=GenParams(temperature=0)))
print(r.text, r.usage.output_tokens, r.cost_usd, r.latency_ms)
```

설정 파일도, 레지스트리도, 데이터셋도 필요 없다.

> 상태: M0에서 골격만. 어댑터 구현은 M1(cloud) · M3(selfhosted·service).
