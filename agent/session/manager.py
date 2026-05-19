"""会话管理器。"""

from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agent.core.types import Message
from agent.session.index import SessionIndex, SessionIndexError
from agent.session.models import SessionMeta
from agent.session.store import SessionStore

PREVIEW_MAX_CHARS = 80


def _message_text(message: Message) -> str:
    """提取消息可展示文本。"""
    if isinstance(message.content, str):
        return " ".join(message.content.split())
    return " ".join(str(message.content).split())


def build_session_preview(
    messages: list[Message],
    *,
    title: str | None = None,
    session_id: str | None = None,
) -> str | None:
    """根据消息历史生成会话预览。"""
    for role in ("assistant", "user"):
        for message in reversed(messages):
            if message.role != role:
                continue
            text = _message_text(message)
            if text:
                return text[:PREVIEW_MAX_CHARS]

    if title:
        compact_title = " ".join(title.split())
        if compact_title:
            return compact_title[:PREVIEW_MAX_CHARS]

    if session_id:
        return session_id[:8]
    return None


class SessionManagerError(Exception):
    """会话管理器错误。"""


class SessionNotFoundError(SessionManagerError):
    """会话不存在。"""


class SessionExistsError(SessionManagerError):
    """会话已存在。"""


class SessionManager:
    """协调会话索引与消息存储。"""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)
        self._index = SessionIndex(base_dir=self.base_dir)
        self._current_session_id: str | None = None

    @property
    def index(self) -> SessionIndex:
        """返回会话索引。"""
        return self._index

    @property
    def current_session_id(self) -> str | None:
        """返回当前会话 ID。"""
        return self._current_session_id

    def _get_session_dir(self, session_id: str) -> Path:
        """返回会话目录。"""
        return self.base_dir / session_id

    def _get_or_create_store(self, session_id: str) -> SessionStore:
        """返回会话存储。"""
        return SessionStore(base_dir=self._get_session_dir(session_id))

    def create_session(
        self,
        title: str | None = None,
        cwd: str | None = None,
        model: str | None = None,
        approval_mode: str | None = None,
    ) -> SessionMeta:
        """创建新会话并切换为当前会话。"""
        session_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc)
        meta = SessionMeta(
            session_id=session_id,
            title=title,
            created_at=created_at,
            updated_at=created_at,
            cwd=cwd,
            model=model,
            approval_mode=approval_mode,
            preview_text=build_session_preview([], title=title, session_id=session_id),
        )

        store = self._get_or_create_store(session_id)
        store.save_messages([])
        store.save_meta(meta)

        try:
            self._index.add_session(meta)
        except SessionIndexError as exc:
            store.clear()
            raise SessionManagerError(f"Failed to add session to index: {exc}") from exc

        self._current_session_id = session_id
        return meta

    def switch_session(self, session_id: str) -> tuple[SessionMeta, list[Message]]:
        """切换到指定会话。"""
        meta = self._index.get_session(session_id)
        if meta is None:
            raise SessionNotFoundError(f"Session {session_id} not found")

        if self._current_session_id and self._current_session_id != session_id:
            self._refresh_current_session_meta()

        self._current_session_id = session_id
        messages = self.load_current_messages()
        if not meta.preview_text:
            meta.preview_text = build_session_preview(messages, title=meta.title, session_id=meta.session_id)
            self.update_session_meta(meta)
        return meta, messages

    def get_or_create_default_session(
        self,
        cwd: str | None = None,
        model: str | None = None,
        approval_mode: str | None = None,
    ) -> SessionMeta:
        """获取最近会话，若不存在则创建。"""
        sessions = self._index.list_sessions()
        if sessions:
            meta = sessions[0]
            self._current_session_id = meta.session_id
            return meta
        return self.create_session(cwd=cwd, model=model, approval_mode=approval_mode)

    def load_current_messages(self) -> list[Message]:
        """加载当前会话消息。"""
        if not self._current_session_id:
            return []
        return self._get_or_create_store(self._current_session_id).load_messages()

    def save_current_messages(self, messages: list[Message]) -> None:
        """保存当前会话消息。"""
        if not self._current_session_id:
            return
        self._get_or_create_store(self._current_session_id).save_messages(messages)

    def list_sessions(self) -> list[SessionMeta]:
        """列出全部会话。"""
        return self._index.list_sessions()

    def delete_session(self, session_id: str) -> tuple[bool, str]:
        """删除会话。"""
        if not self._index.session_exists(session_id):
            raise SessionNotFoundError(f"Session {session_id} not found")

        is_current = self._current_session_id == session_id
        session_dir = self._get_session_dir(session_id)
        if session_dir.exists():
            shutil.rmtree(session_dir)

        try:
            self._index.remove_session(session_id)
        except SessionIndexError as exc:
            raise SessionManagerError(f"Failed to remove session from index: {exc}") from exc

        hint = ""
        if is_current:
            self._current_session_id = None
            sessions = self._index.list_sessions()
            if sessions:
                preview = sessions[0].preview_text or sessions[0].title or sessions[0].session_id[:8]
                hint = f"Current session deleted. Resume: {preview}"
            else:
                hint = "Current session deleted. No other sessions available. Use '/session new' to create one."
        return True, hint

    def update_session_meta(self, meta: SessionMeta) -> None:
        """更新会话元数据并同步到索引与 meta 文件。"""
        self._index.update_session(meta)
        self._get_or_create_store(meta.session_id).save_meta(meta)

    def _refresh_current_session_meta(self) -> None:
        """基于当前消息刷新会话元数据。"""
        if not self._current_session_id:
            return

        store = self._get_or_create_store(self._current_session_id)
        messages = store.load_messages()
        meta = self._index.get_session(self._current_session_id)
        if meta is None:
            return

        meta.updated_at = datetime.now(timezone.utc)
        meta.message_count = len(messages)
        meta.preview_text = build_session_preview(messages, title=meta.title, session_id=meta.session_id)
        self.update_session_meta(meta)

    def get_current_meta(self) -> SessionMeta | None:
        """返回当前会话元数据。"""
        if not self._current_session_id:
            return None
        return self._index.get_session(self._current_session_id)

    def set_current_approval_mode(self, approval_mode: str | None) -> SessionMeta:
        """设置当前会话审批模式。"""
        meta = self.get_current_meta()
        if meta is None:
            raise SessionManagerError("Current session is not available.")
        meta.approval_mode = approval_mode
        self.update_session_meta(meta)
        return meta

    def persist_current(self, messages: list[Message], tokens_used: int = 0) -> None:
        """持久化当前会话消息并刷新元数据。"""
        if not self._current_session_id:
            return

        self.save_current_messages(messages)

        meta = self.get_current_meta()
        if meta is None:
            return
        meta.update_message_count(len(messages))
        meta.add_tokens(tokens_used)
        meta.preview_text = build_session_preview(messages, title=meta.title, session_id=meta.session_id)
        self.update_session_meta(meta)
