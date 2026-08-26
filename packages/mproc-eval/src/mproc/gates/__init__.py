"""mproc.gates — 임계값 · 슬라이스 · 드리프트 · 회귀 판정 -> CI exit code.

| 규칙 | 묻는 것 | 베이스라인 |
|---|---|---|
| `ThresholdGate` | 이 선 아래로 내려갔는가 | 필요 없음 |
| `SliceGate` | 평균 뒤에서 특정 태그가 무너졌는가 | 필요 없음 |
| `RegressionGate` | 어제보다 나빠졌는가 (기본은 케이스를 짝지어 본다) | 필요 |
| `DriftGate` | 비교의 전제가 유지되는가 | 필요 |
| `FlipGate` | 평균은 같은데 다른 케이스가 깨졌는가 | 필요 |

exit code: **0** 통과 · **1** 위반 · **2** 비교 불가(골든셋이 바뀌었다, 베이스라인이 없다).

`mproc.core`만 import 한다. 요약 딕셔너리 두 개를 받아 판정만 한다 --
어디서 읽었는지, 어떻게 보여줄지는 모른다.
"""

from mproc.gates.rules import (
    CompositeGate,
    DriftGate,
    FlipGate,
    RegressionGate,
    SliceGate,
    ThresholdGate,
    build_gate,
    overlaps,
    paired_change,
)

__all__ = [
    "build_gate",
    "CompositeGate",
    "ThresholdGate",
    "SliceGate",
    "RegressionGate",
    "DriftGate",
    "FlipGate",
    "overlaps",
    "paired_change",
]
