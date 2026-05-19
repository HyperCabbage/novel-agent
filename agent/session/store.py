"""会话消息持久化存储。"""

from __future__ import annotations

import threading
from contextlib import suppress
from pathlib import Path

from agent.core.types import Message
from agent.session.io import atomic_write_json, load_json_safe
from agent.session.models import SessionMeta, SessionMetaAdapter


class SessionStoreError(Exception):
    """会话存储读写失败时抛出。"""


class SessionStore:
    """基于 JSON 文件的会话消息与元数据存储。"""

    MESSAGES_FILE = "messages.json"
    META_FILE = "meta.json"

    def __init__(self, base_dir: str | Path) -> None:
        """初始化会话存储。"""
        self.base_dir = Path(base_dir)
        self._write_lock = threading.Lock()

    def _get_messages_path(self) -> Path:
        """返回消息文件路径。"""
        return self.base_dir / self.MESSAGES_FILE

    def _get_meta_path(self) -> Path:
        """返回元数据文件路径。"""
        return self.base_dir / self.META_FILE

    def _ensure_dir(self) -> None:
        """确保会话目录存在。"""
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save_messages(self, messages: list[Message]) -> None:
        """原子化保存消息列表。"""
        with self._write_lock:
            self._ensure_dir()
            atomic_write_json(
                data=[msg.model_dump(mode="json") for msg in messages],
                target_path=self._get_messages_path(),
                base_dir=self.base_dir,
                error_class=SessionStoreError,
                error_message="Failed to persist messages: {target}",
            )

    def load_messages(self) -> list[Message]:
        """加载消息列表，不存在时返回空列表。"""
        messages_path = self._get_messages_path()
        if not messages_path.exists():
            return []

        raw_data = load_json_safe(
            path=messages_path,
            error_class=SessionStoreError,
            error_message="Messages file is unreadable or corrupted: {path}",
        )
        if not isinstance(raw_data, list):
            raise SessionStoreError(f"Messages file must contain a JSON list: {messages_path}")
        return [Message(**msg) for msg in raw_data]

    def has_messages(self) -> bool:
        """返回是否存在消息文件。"""
        return self._get_messages_path().exists()

    def save_meta(self, meta: SessionMeta) -> None:
        """原子化保存会话元数据。"""
        with self._write_lock:
            self._ensure_dir()
            atomic_write_json(
                data=meta.to_dict(),
                target_path=self._get_meta_path(),
                base_dir=self.base_dir,
                error_class=SessionStoreError,
                error_message="Failed to persist meta: {target}",
            )

    def load_meta(self) -> SessionMeta:
        """加载会话元数据。"""
        raw_data = load_json_safe(
            path=self._get_meta_path(),
            error_class=SessionStoreError,
            error_message="Meta file does not exist: {path}",
        )
        return SessionMetaAdapter.from_dict(raw_data)

    def has_meta(self) -> bool:
        """返回是否存在元数据文件。"""
        return self._get_meta_path().exists()

    def delete_messages(self) -> None:
        """删除消息文件。"""
        messages_path = self._get_messages_path()
        if messages_path.exists():
            messages_path.unlink()

    def clear(self) -> None:
        """清空当前会话目录中的消息文件。"""
        self.delete_messages()
        if self.base_dir.exists():
            with suppress(OSError):
                self.base_dir.rmdir()
