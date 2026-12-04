from __future__ import annotations

import requests

from .hardware import HardwareProfile
from .loader import ProviderConfig


def call_ollama(
    cfg: ProviderConfig,
    prompt: str,
    system_prompt: str,
    profile_may: HardwareProfile,
    max_tokens: int,
) -> str:
    from .gateway_providers import call_ollama

    return call_ollama(cfg, prompt, system_prompt, profile_may, max_tokens)


def call_openai_compatible(
    cfg: ProviderConfig,
    prompt: str,
    system_prompt: str,
    max_tokens: int,
) -> str:
    from .gateway_providers import call_openai_compatible

    return call_openai_compatible(cfg, prompt, system_prompt, max_tokens)
