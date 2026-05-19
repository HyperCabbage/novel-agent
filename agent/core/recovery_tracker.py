"""会话恢复追踪模块。"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_DEFAULT_RECOVERY_DIR = Path.home() / ".sprite" / "recovery"
_logger = logging.getLogger(__name__)


@dataclass
class SessionRecoveryMetadata:
    """恢复点元数据。"""

    session_id: str
    recovery_point: str
    timestamp: float = field(default_factory=time.time)
    turn_id: str | None = None
    step_id: str | None = None
    reason: str | None = "manual"
    log_file_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "session_id": self.session_id,
            "turn_id": self.turn_id,
            "step_id": self.step_id,
            "recovery_point": self.recovery_point,
            "timestamp": self.timestamp,
            "reason": self.reason,
            "log_file_path": self.log_file_path,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionRecoveryMetadata:
        """从字典恢复对象。"""
        payload = data.copy()
        if "log_file_path" in payload and payload["log_file_path"] is not None:
            payload["log_file_path"] = str(payload["log_file_path"])
        return cls(**payload)


class RecoveryTracker:
    """恢复点记录器。"""

    def __init__(self, recovery_dir: str | Path | None = None) -> None:
        """初始化恢复目录。"""
        self.recovery_dir = Path(recovery_dir) if recovery_dir else _DEFAULT_RECOVERY_DIR
        self.recovery_dir.mkdir(parents=True, exist_ok=True)

    def _get_recovery_file(self, session_id: str) -> Path:
        """返回恢复文件路径。"""
        return self.recovery_dir / f"{session_id}.recovery.json"

    def record_recovery_point(
        self,
        session_id: str,
        turn_id: str | None,
        step_id: str | None = None,
        recovery_point: str = "step_start",
        reason: str | None = "manual",
        log_file_path: str | Path | None = None,
    ) -> SessionRecoveryMetadata | None:
        """记录恢复点。"""
        metadata = SessionRecoveryMetadata(
            session_id=session_id,
            turn_id=turn_id,
            step_id=step_id,
            recovery_point=recovery_point,
            timestamp=time.time(),
            reason=reason,
            log_file_path=str(log_file_path) if log_file_path is not None else None,
        )

        recovery_file = self._get_recovery_file(session_id)
        try:
            with open(recovery_file, "w", encoding="utf-8") as handle:
                json.dump(metadata.to_dict(), handle, indent=2, ensure_ascii=False)
            return metadata
        except OSError as exc:
            _logger.debug("Failed to write recovery file for session %s: %s", session_id, exc)
            return None

    def get_last_recovery_point(self, session_id: str) -> SessionRecoveryMetadata | None:
        """获取最近恢复点。"""
        recovery_file = self._get_recovery_file(session_id)
        if not recovery_file.exists():
            return None

        try:
            with open(recovery_file, encoding="utf-8") as handle:
                payload = json.load(handle)
            return SessionRecoveryMetadata.from_dict(payload)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return None

    def clear_recovery_point(self, session_id: str) -> bool:
        """清理恢复点。"""
        recovery_file = self._get_recovery_file(session_id)
        if not recovery_file.exists():
            return True

        try:
            recovery_file.unlink()
            return True
        except OSError:
            return False

    def list_recovery_sessions(self) -> list[str]:
        """列出有恢复点的会话。"""
        sessions: list[str] = []
        for item in self.recovery_dir.glob("*.recovery.json"):
            sessions.append(item.stem.replace(".recovery", ""))
        return sessions
