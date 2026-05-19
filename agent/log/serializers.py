"""日志序列化与脱敏函数。"""

from __future__ import annotations

from typing import Any

from agent.core.types import Message
from agent.log.constants import SENSITIVE_KEYWORDS


def preview_text(text: str, *, max_text_chars: int) -> str:
    """生成文本预览。"""
    if len(text) <= max_text_chars:
        return text
    omitted = len(text) - max_text_chars
    return f"{text[:max_text_chars]}\n...[truncated {omitted} chars]"


def prepare_content(value: Any, *, full_content: bool, max_text_chars: int) -> Any:
    """递归裁剪日志内容。"""
    if full_content:
        return value
    if isinstance(value, str):
        return preview_text(value, max_text_chars=max_text_chars)
    if isinstance(value, list):
        return [prepare_content(item, full_content=full_content, max_text_chars=max_text_chars) for item in value]
    if isinstance(value, dict):
        return {
            key: prepare_content(item, full_content=full_content, max_text_chars=max_text_chars)
            for key, item in value.items()
        }
    return value


def is_sensitive_key(key: str) -> bool:
    """判断字段名是否敏感。"""
    normalized = key.lower().replace("-", "_")
    return any(keyword in normalized for keyword in SENSITIVE_KEYWORDS)


def redact_payload(value: Any, *, redact_secrets: bool) -> Any:
    """递归脱敏结构化载荷。"""
    if not redact_secrets:
        return value
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            if is_sensitive_key(str(key)):
                redacted[key] = "***"
            else:
                redacted[key] = redact_payload(item, redact_secrets=redact_secrets)
        return redacted
    if isinstance(value, list):
        return [redact_payload(item, redact_secrets=redact_secrets) for item in value]
    return value


def serialize_message(
    message: Message,
    *,
    redact_secrets: bool,
    full_content: bool,
    max_text_chars: int,
) -> dict[str, Any]:
    """序列化统一消息。"""
    payload = {
        "role": message.role,
        "content": prepare_content(
            message.content,
            full_content=full_content,
            max_text_chars=max_text_chars,
        ),
    }
    if message.thinking:
        payload["thinking"] = prepare_content(
            message.thinking,
            full_content=full_content,
            max_text_chars=max_text_chars,
        )
    if message.tool_calls:
        payload["tool_calls"] = [item.model_dump() for item in message.tool_calls]
    if message.tool_call_id:
        payload["tool_call_id"] = message.tool_call_id
    if message.name:
        payload["name"] = message.name
    return redact_payload(payload, redact_secrets=redact_secrets)


def message_contains_serialized_payload(message: str) -> bool:
    """判断消息文本中是否已经内嵌结构化载荷。"""
    return "\n\n{" in message or "\n\n[" in message
