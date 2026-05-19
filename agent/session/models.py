"""会话数据模型定义。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class SessionMeta(BaseModel):
    """会话元数据模型。"""

    session_id: str = Field(..., description="会话唯一标识")
    title: str | None = Field(None, description="会话标题")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), description="创建时间")
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), description="更新时间")
    message_count: int = Field(0, ge=0, description="消息数量")
    tokens_used: int = Field(0, ge=0, description="累计 token 使用量")
    cwd: str | None = Field(None, description="会话工作目录")
    model: str | None = Field(None, description="模型名称")
    approval_mode: str | None = Field(None, description="会话审批模式")
    preview_text: str | None = Field(None, description="会话预览文本")

    def to_dict(self) -> dict[str, Any]:
        """转换为可序列化字典。"""
        return self.model_dump(mode="json")

    def update_message_count(self, count: int) -> None:
        """更新消息数量与更新时间。"""
        self.message_count = count
        self.updated_at = datetime.now(timezone.utc)

    def add_tokens(self, tokens: int) -> None:
        """累加 token 使用量并更新时间。"""
        self.tokens_used += tokens
        self.updated_at = datetime.now(timezone.utc)


class SessionMetaAdapter:
    """会话元数据适配器，负责兼容旧格式。"""

    LEGACY_FIELD_MAP: dict[str, str] = {
        "id": "session_id",
        "created": "created_at",
        "last_updated": "updated_at",
        "msg_count": "message_count",
        "token_count": "tokens_used",
    }

    @classmethod
    def from_legacy(cls, data: dict[str, Any]) -> SessionMeta:
        """从 legacy 格式转换。"""
        converted: dict[str, Any] = {}
        for legacy_key, new_key in cls.LEGACY_FIELD_MAP.items():
            if legacy_key in data:
                converted[new_key] = data[legacy_key]

        for key, value in data.items():
            if key not in cls.LEGACY_FIELD_MAP:
                converted[key] = value

        for field_name in ("created_at", "updated_at"):
            if field_name not in converted:
                continue
            value = converted[field_name]
            if not isinstance(value, str):
                continue
            try:
                converted[field_name] = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                try:
                    converted[field_name] = datetime.fromtimestamp(float(value), tz=timezone.utc)
                except (ValueError, TypeError):
                    converted[field_name] = datetime.now(timezone.utc)

        if "session_id" not in converted:
            converted["session_id"] = converted.get("id", "unknown")

        return SessionMeta(**converted)

    @classmethod
    def is_legacy_format(cls, data: dict[str, Any]) -> bool:
        """判断是否为旧格式。"""
        return "id" in data and "created" in data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionMeta:
        """从字典创建会话元数据。"""
        normalized = cls.normalize(data)
        return SessionMeta(**normalized)

    @classmethod
    def normalize(cls, data: dict[str, Any]) -> dict[str, Any]:
        """标准化字典格式。"""
        if cls.is_legacy_format(data):
            return cls.from_legacy(data).to_dict()
        normalized = dict(data)
        normalized.setdefault("approval_mode", None)
        normalized.setdefault("preview_text", None)
        return normalized
