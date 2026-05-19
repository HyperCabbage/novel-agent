"""Novel TUI 状态管理。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class NovelTuiState:
    """小说 TUI 全局状态。"""

    messages: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    workspace: Path | None = None
    running_result: str = ""
    phase: str = ""

    def update(self, msg: str) -> None:
        self.messages.append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

    @staticmethod
    def push(msg: str) -> "NovelTuiState":
        state = NovelTuiState()
        state.update(msg)
        return state