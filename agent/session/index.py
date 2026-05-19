"""会话索引管理

管理会话列表，提供添加、删除、列表查询功能。
支持按更新时间排序，实现原子写入模式。
"""

from __future__ import annotations

import threading
from pathlib import Path

from agent.session.io import atomic_write_json, load_json_safe
from agent.session.models import SessionMeta, SessionMetaAdapter


class SessionIndexError(Exception):
    """当会话索引无法安全读写持久化数据时抛出。"""


class SessionIndex:
    """会话索引管理器

    维护会话元数据列表，支持按更新时间降序排列。
    使用原子写入模式确保数据安全。
    线程安全。
    """

    INDEX_FILE = "index.json"

    def __init__(self, base_dir: str | Path) -> None:
        """初始化会话索引

        Args:
            base_dir: 会话根目录（通常为 ~/.sprite/sessions/）
        """
        self.base_dir = Path(base_dir)
        self._write_lock = threading.Lock()

    def _get_index_path(self) -> Path:
        """获取索引文件路径"""
        return self.base_dir / self.INDEX_FILE

    def _ensure_dir(self) -> None:
        """确保目录存在"""
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _load_index(self) -> list[dict]:
        """加载索引数据"""
        index_path = self._get_index_path()
        if not index_path.exists():
            return []

        raw_data = load_json_safe(
            path=index_path,
            error_class=SessionIndexError,
            error_message="Index file is unreadable or corrupted: {path}",
        )

        if not isinstance(raw_data, list):
            raise SessionIndexError(f"Index file must contain a JSON list: {index_path}")

        return raw_data

    def _save_index(self, sessions: list[dict]) -> None:
        """保存索引数据（原子写入）"""
        self._ensure_dir()
        index_path = self._get_index_path()

        atomic_write_json(
            data=sessions,
            target_path=index_path,
            base_dir=self.base_dir,
            error_class=SessionIndexError,
            error_message="Failed to persist index: {target}",
        )

    def add_session(self, meta: SessionMeta) -> None:
        """添加会话到索引

        Args:
            meta: 会话元数据

        Raises:
            SessionIndexError: 当会话已存在时抛出
        """
        with self._write_lock:
            sessions = self._load_index()

            # 检查是否已存在
            session_ids = [s.get("session_id") for s in sessions]
            if meta.session_id in session_ids:
                raise SessionIndexError(f"Session {meta.session_id} already exists")

            # 添加新会话
            sessions.append(meta.to_dict())
            self._save_index(sessions)

    def remove_session(self, session_id: str) -> None:
        """从索引中移除会话

        Args:
            session_id: 要移除的会话 ID

        Raises:
            SessionIndexError: 当会话不存在时抛出
        """
        with self._write_lock:
            sessions = self._load_index()

            # 查找并移除
            original_count = len(sessions)
            sessions = [s for s in sessions if s.get("session_id") != session_id]

            if len(sessions) == original_count:
                raise SessionIndexError(f"Session {session_id} not found")

            self._save_index(sessions)

    def list_sessions(self) -> list[SessionMeta]:
        """列出所有会话（按更新时间降序）

        Returns:
            会话元数据列表
        """
        sessions = self._load_index()

        # 转换并排序
        metas: list[SessionMeta] = []
        for s in sessions:
            # 标准化 legacy 格式
            normalized = SessionMetaAdapter.normalize(s)
            metas.append(SessionMeta(**normalized))

        # 按更新时间降序排列
        metas.sort(key=lambda m: m.updated_at, reverse=True)
        return metas

    def get_session(self, session_id: str) -> SessionMeta | None:
        """获取指定会话的元数据

        Args:
            session_id: 会话 ID

        Returns:
            会话元数据，如果不存在则返回 None
        """
        sessions = self._load_index()
        for s in sessions:
            if s.get("session_id") == session_id:
                normalized = SessionMetaAdapter.normalize(s)
                return SessionMeta(**normalized)
        return None

    def update_session(self, meta: SessionMeta) -> None:
        """更新会话元数据

        Args:
            meta: 更新后的会话元数据

        Raises:
            SessionIndexError: 当会话不存在时抛出
        """
        with self._write_lock:
            sessions = self._load_index()

            # 查找并更新
            found = False
            for i, s in enumerate(sessions):
                if s.get("session_id") == meta.session_id:
                    sessions[i] = meta.to_dict()
                    found = True
                    break

            if not found:
                raise SessionIndexError(f"Session {meta.session_id} not found")

            self._save_index(sessions)

    def session_exists(self, session_id: str) -> bool:
        """检查会话是否存在"""
        sessions = self._load_index()
        return any(s.get("session_id") == session_id for s in sessions)

    def clear(self) -> None:
        """清空索引"""
        with self._write_lock:
            self._save_index([])
