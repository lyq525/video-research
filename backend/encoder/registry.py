"""编码器注册表：延迟绑定 + 可替换实现（可修改性/可集成性）。

默认始终使用本地双编码器；如未来需要接入 CLIP 等外部编码器，
只需实现 EncoderPort 并在此注册，检索服务无需改动。
"""

from __future__ import annotations

from typing import Callable

from ..config import Settings
from .model import LocalDualEncoder
from .text import Lexicon

_REGISTRY: dict[str, Callable[[Settings, Lexicon], object]] = {}


def register(name: str, factory: Callable[[Settings, Lexicon], object]) -> None:
    _REGISTRY[name] = factory


def available() -> list[str]:
    return sorted({"local-dual-encoder", *_REGISTRY})


def create(name: str, settings: Settings, lexicon: Lexicon):
    if name == "local-dual-encoder":
        return LocalDualEncoder(
            settings.model_path, lexicon, temperature=settings.concept_temperature
        )
    if name not in _REGISTRY:
        raise ValueError(f"未知编码器: {name}")
    return _REGISTRY[name](settings, lexicon)
