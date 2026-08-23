"""이름 → 구현 매핑. **선택적 편의 기능이다.**

설정 파일에 `type: cloud.anthropic`이라고 적으면 그 클래스를 찾아 주는 것이 전부다.
클래스를 직접 import 해서 쓰는 길은 항상 열려 있다 — 그게 기본이고, 이건 편의다.

무거운 패키지는 **필요할 때만** 불러온다. `mproc-eval`을 깔았다고 해서
`mproc-providers`나 `anthropic` SDK까지 딸려오지는 않는다.
"""

from __future__ import annotations

import re
from typing import Any

from mproc.core import ContractViolation

__all__ = [
    "build_dataset_source",
    "build_media_store",
    "build_provider",
    "build_renderer",
    "build_parser",
    "build_scorers",
]


def _require(module: str, extra: str) -> Any:
    import importlib

    try:
        return importlib.import_module(module)
    except ImportError as e:
        raise ImportError(
            f"{module}이 없다. pip install '{extra}' — 설정에서 이 기능을 쓰려면 필요하다"
        ) from e


def _split(spec: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    kwargs = dict(spec)
    type_ = kwargs.pop("type", None)
    if not type_:
        raise ContractViolation(f"설정에 type이 없다: {spec}")
    return str(type_), kwargs


# --------------------------------------------------------------------- 데이터셋


def build_dataset_source(spec: dict[str, Any]) -> Any:
    type_, kwargs = _split(spec)
    if type_ == "jsonl":
        from mproc.datasets import JsonlDataset

        return JsonlDataset(**kwargs)
    raise ContractViolation(f"모르는 데이터셋 형식: {type_} (지원: jsonl)")


# --------------------------------------------------------------------- 프로바이더


def build_provider(spec: dict[str, Any]) -> Any:
    """`cloud.anthropic` · `fake`.

    `selfhosted.*`와 `service.*`는 M3.
    """
    type_, kwargs = _split(spec)

    if type_ == "fake":
        return _fake_provider(**kwargs)

    if type_ == "cloud.anthropic":
        mod = _require("mproc.providers.cloud", "mproc-providers[anthropic]")
        return mod.AnthropicProvider(**kwargs)

    if type_ in ("selfhosted.openai_compat", "selfhosted.vllm", "selfhosted.tgi"):
        mod = _require("mproc.providers.selfhosted", "mproc-providers[selfhosted]")
        return mod.OpenAICompatProvider(**kwargs)

    if type_ == "selfhosted.ollama":
        mod = _require("mproc.providers.selfhosted", "mproc-providers[selfhosted]")
        return mod.OllamaProvider(**kwargs)

    if type_ == "service.http_endpoint":
        mod = _require("mproc.providers.service", "mproc-providers[service]")
        return mod.HttpEndpointProvider(**kwargs)

    raise ContractViolation(
        f"모르는 프로바이더: {type_} (지원: cloud.anthropic, "
        "selfhosted.openai_compat, selfhosted.ollama, service.http_endpoint, fake)"
    )


def _fake_provider(
    *,
    responses: list[str] | None = None,
    script: dict[str, str] | None = None,
    latency_ms: int = 0,
    cost_per_call: float = 0.0,
    **kw: Any,
) -> Any:
    """설정 파일로 만들 수 있는 페이크. 파이프라인 연기 테스트용.

    `script`는 `정규식 → 응답 템플릿` 매핑이다. 프롬프트에 처음 맞는 규칙이 이긴다.
    응답 템플릿에서는 `\\1` 같은 역참조를 쓸 수 있다.

        script:
          "CU 삼성점": '{"total": 0}'          # 이 가맹점만 일부러 틀린다
          "총액: (\\d+)": '{"total": \\1}'      # 나머지는 제대로 읽는다

    **호출 순서와 무관하게 결정적이다.** 동시 실행 중에도 결과가 흔들리지 않는다.
    """
    from mproc.core.testing import FakeProvider

    respond = None
    if script:
        rules = [(re.compile(p, re.DOTALL), t) for p, t in script.items()]

        def respond(req: Any) -> str:  # noqa: F811 - 조건부 정의
            for pattern, template in rules:
                m = pattern.search(req.prompt)
                if m:
                    return m.expand(template) if m.groups() else template
            return "(맞는 규칙 없음)"

    return FakeProvider(
        responses=responses or ["ok"],
        respond=respond,
        latency_ms=latency_ms,
        cost_per_call=cost_per_call,
        **kw,
    )


# --------------------------------------------------------------------- 미디어


def build_media_store(spec: dict[str, Any] | None) -> Any:
    """케이스에 미디어가 있으면 필요하다. 없으면 None을 돌려준다."""
    if not spec:
        return None
    kwargs = dict(spec)
    kwargs.pop("type", None)  # 지금은 하나뿐이라 type을 안 적어도 된다
    mod = _require("mproc.media", "mproc-toolkit[image]")
    return mod.MediaLoader(**kwargs)


# --------------------------------------------------------------------- 프롬프트


def build_renderer(spec: dict[str, Any]) -> Any:
    mod = _require("mproc.prompts", "mproc-toolkit")
    kwargs = dict(spec)
    template = kwargs.pop("template", None)
    text = kwargs.pop("text", None)
    if template:
        return mod.PromptTemplate.from_file(template, **kwargs)
    if text:
        return mod.PromptTemplate(text, **kwargs)
    raise ContractViolation("프롬프트 설정에 template(파일 경로)이나 text가 필요하다")


# --------------------------------------------------------------------- 파서


def build_parser(spec: dict[str, Any] | None) -> Any:
    if not spec:
        return None
    type_, kwargs = _split(spec)
    mod = _require("mproc.parsers", "mproc-toolkit")
    parsers = {
        "json": "JsonParser",
        "json_parser": "JsonParser",
        "regex": "RegexParser",
        "code": "CodeParser",
    }
    if type_ not in parsers:
        raise ContractViolation(
            f"모르는 파서: {type_} (지원: {', '.join(sorted(set(parsers)))})"
        )
    return getattr(mod, parsers[type_])(**kwargs)


# --------------------------------------------------------------------- 채점자


_SCORERS: dict[str, str] = {
    # rule - 비용 0
    "exact_match": "ExactMatch",
    "field_exact": "FieldExact",
    "contains": "Contains",
    "regex": "RegexMatch",
    "latency_budget": "LatencyBudget",
    "parse_ok": "ParseOk",
    "numeric_tolerance": "NumericTolerance",
    "json_schema": "JsonSchema",
    # text - 정답이 문장일 때
    "edit_similarity": "EditSimilarity",
    "rouge_l": "RougeL",
    "token_f1": "TokenF1",
    # vlm - 이미지 과제
    "cer": "CharErrorRate",
    "wer": "WordErrorRate",
    "bbox_iou": "BboxIoU",
    "counting": "CountingAccuracy",
}


def build_scorers(specs: list[Any] | None) -> list[Any]:
    """`["exact_match", {"type": "latency_budget", "limit_ms": 5000}]` 둘 다 받는다."""
    import mproc.scorers as scorers

    out = []
    for spec in specs or []:
        if isinstance(spec, str):
            type_, kwargs = spec, {}
        else:
            type_, kwargs = _split(spec)
        cls_name = _SCORERS.get(type_)
        if cls_name is None:
            raise ContractViolation(
                f"모르는 채점자: {type_} (지원: {', '.join(sorted(_SCORERS))})"
            )
        out.append(getattr(scorers, cls_name)(**kwargs))
    return out
