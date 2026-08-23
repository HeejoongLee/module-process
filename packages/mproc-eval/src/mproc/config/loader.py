"""YAML → 생성자 인자 번역기. **주변부다.**

다른 모듈은 `config`의 존재를 모른다. 여기서 나온 값은 전부 평범한 생성자 인자로
전달되고, 받는 쪽 시그니처에 `Config` 타입이 등장하는 일은 없다.

`${VAR}`는 환경변수로 치환한다. **API 키는 환경변수로만 받는다**(D6) —
설정 파일에 원문을 적으면 그게 그대로 저장소에 커밋된다.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from mproc.core import ContractViolation, config_hash
from pydantic import BaseModel, Field

__all__ = ["Config", "RunConfig", "load_config", "substitute_env"]

_ENV = re.compile(r"\$\{([^}:]+)(?::-([^}]*))?\}")


def substitute_env(text: str) -> str:
    """`${VAR}` · `${VAR:-기본값}`을 치환한다. 없으면 시끄럽게 실패한다."""

    def one(m: re.Match[str]) -> str:
        name, default = m.group(1).strip(), m.group(2)
        # 이름 자체가 이상해도 조용히 넘어가지 않는다.
        # ${SERVICE-URL} 같은 오타가 그대로 값이 되면 엉뚱한 곳에 요청을 보낸다.
        value = os.environ.get(name, default)
        if value is None:
            raise ContractViolation(
                f"환경변수 {name}이 설정되지 않았다. "
                f"export {name}=... 하거나 ${{{name}:-기본값}} 형태로 적어라"
            )
        return value

    return _ENV.sub(one, text)


class RunConfig(BaseModel):
    name: str = "run"
    seed: int | None = None
    max_cost_usd: float | None = None
    max_requests: int | None = None
    concurrency: int = 8
    max_attempts: int = 4
    cache_dir: str | None = ".cache"
    cache_mode: str = "read_write"
    output_dir: str = "runs"
    rate_limit: float | None = None


class Config(BaseModel):
    """설정 파일 한 벌.

    `dataset`·`provider` 같은 항목을 굳이 타입으로 굳히지 않고 dict로 둔다.
    번역기의 일은 값을 넘기는 것이지, 부품의 생성자를 여기에 복사해 두는 것이 아니다.
    """

    run: RunConfig = Field(default_factory=RunConfig)
    dataset: dict[str, Any]
    provider: dict[str, Any]
    prompt: dict[str, Any]
    media: dict[str, Any] | None = None  # 케이스에 이미지가 있을 때만
    params: dict[str, Any] = Field(default_factory=dict)
    parser: dict[str, Any] | None = Field(default_factory=lambda: {"type": "json"})
    scorers: list[Any] = Field(default_factory=list)
    gate: dict[str, Any] | None = None  # M5에서 쓴다

    source_path: str | None = None

    def hash(self) -> str:
        """설정 지문. manifest에 남겨 "같은 조건인가"의 근거로 쓴다."""
        return config_hash(self.model_dump(exclude={"source_path"}))


def load_config(path: str | os.PathLike[str]) -> Config:
    try:
        import yaml
    except ImportError as e:  # pragma: no cover - 설치 안내
        raise ImportError("PyYAML이 없다. pip install mproc-eval") from e

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"설정 파일이 없다: {p}")

    raw = substitute_env(p.read_text(encoding="utf-8"))
    data = yaml.safe_load(raw) or {}
    if not isinstance(data, dict):
        raise ContractViolation(f"{p}: 최상위가 매핑이어야 한다")

    data["source_path"] = str(p)
    try:
        return Config.model_validate(data)
    except Exception as e:
        raise ContractViolation(f"{p} 설정 오류: {e}") from e
