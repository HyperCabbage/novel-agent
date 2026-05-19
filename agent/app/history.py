
"""Sprite 会话历史辅助逻辑。"""

from __future__ import annotations

from dataclasses import dataclass

from .runtime import RuntimeBundle


@dataclass(frozen=True)
class HistorySummary:
    """当前会话历史摘要。"""

    message_count: int
    estimated_tokens: int


def summarize_history(bundle: RuntimeBundle) -> HistorySummary:
    """返回当前智能体消息历史的数量和词元估算。"""
    messages = bundle.services.agent.get_history()
    estimated_tokens = bundle.services.agent.estimate_tokens()
    return HistorySummary(
        message_count=len(messages),
        estimated_tokens=estimated_tokens,
    )
