"""交互式初始化使用的内置模型提供商预设。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderPreset:
    """面向用户的提供商选项，以及它对应的运行时协议。"""

    id: str
    label: str
    provider: str
    api_base: str
    default_model: str


PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "minimax": ProviderPreset(
        id="minimax",
        label="MiniMax",
        provider="anthropic",
        api_base="https://api.minimaxi.com/anthropic",
        default_model="MiniMax-M2.7",
    ),
    "zhipu": ProviderPreset(
        id="zhipu",
        label="ZhipuAI",
        provider="openai",
        api_base="https://open.bigmodel.cn/api/paas/v4/",
        default_model="glm-5.1",
    ),
    "anthropic": ProviderPreset(
        id="anthropic",
        label="Anthropic",
        provider="anthropic",
        api_base="https://api.anthropic.com",
        default_model="claude-sonnet-4-5",
    ),
    "openai": ProviderPreset(
        id="openai",
        label="OpenAI",
        provider="openai",
        api_base="https://api.openai.com/v1",
        default_model="gpt-4.1",
    ),
}


def get_provider_preset(provider_id: str) -> ProviderPreset:
    """按标识返回内置提供商预设。"""
    try:
        return PROVIDER_PRESETS[provider_id]
    except KeyError as exc:
        known = ", ".join(PROVIDER_PRESETS)
        raise ValueError(f"Unknown provider preset '{provider_id}'. Choose one of: {known}") from exc
