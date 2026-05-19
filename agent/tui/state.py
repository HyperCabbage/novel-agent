"""TUI 状态定义。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from agent.tui.models import (
    AssistantStreamBuffer,
    PendingApprovalViewModel,
    SessionListItem,
    ToolCallViewModel,
    TranscriptItem,
)


@dataclass
class ComposerState:
    """输入框与命令补全状态。"""

    input_text: str = ""
    command_query: str = ""
    command_selected_index: int = 0


@dataclass
class TuiState:
    """TUI 顶层状态树。"""

    transcript_items: list[TranscriptItem] = field(default_factory=list)
    active_stream: AssistantStreamBuffer | None = None
    active_tool_invocations: dict[str, ToolCallViewModel] = field(default_factory=dict)
    status_primary: str = "Ready"
    status_secondary: str = ""
    runtime_hints: str = ""
    context_total_tokens: int | None = None
    context_used_tokens: int | None = None
    context_remaining_tokens: int | None = None
    context_remaining_percent: int | None = None
    sessions: list[SessionListItem] = field(default_factory=list)
    selected_session_id: str | None = None
    composer_state: ComposerState = field(default_factory=ComposerState)
    pending_approval: PendingApprovalViewModel | None = None
    running: bool = False
    last_step_elapsed_ms: int | None = None
    turn_tool_count: int = 0
    turn_tool_errors: int = 0
    turn_started_at: datetime | None = None
