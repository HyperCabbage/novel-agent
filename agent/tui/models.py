"""TUI 领域模型定义。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


def utc_now() -> datetime:
    """返回带时区的当前 UTC 时间。"""
    return datetime.now(timezone.utc)


class TranscriptItemKind(str, Enum):
    """转录项类型。"""

    USER_MESSAGE = "user_message"
    ASSISTANT_STREAM = "assistant_stream"
    ASSISTANT_FINAL = "assistant_final"
    REASONING_SUMMARY = "reasoning_summary"
    TOOL_CALL = "tool_call"
    COMMAND_RESULT = "command_result"
    PLAN_PROPOSED = "plan_proposed"
    PLAN_UPDATE = "plan_update"
    CONTEXT_COMPACTED = "context_compacted"
    SEPARATOR = "separator"
    STATUS_NOTE = "status_note"
    ERROR = "error"


class TranscriptItemStatus(str, Enum):
    """转录项状态。"""

    READY = "ready"
    STREAMING = "streaming"
    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"
    BLOCKED = "blocked"


class ToolCallState(str, Enum):
    """工具调用状态。"""

    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"
    APPROVAL_REQUIRED = "approval_required"


@dataclass
class PlanStepViewModel:
    """计划步骤视图模型。"""

    text: str
    status: str = "pending"


@dataclass
class ToolCallViewModel:
    """工具调用视图模型。"""

    tool_name: str
    invocation_id: str | None = None
    tool_call_id: str | None = None
    arguments: dict[str, object] = field(default_factory=dict)
    state: ToolCallState = ToolCallState.RUNNING
    summary_kind: str = "generic"
    request_line: str = ""
    detail_lines: list[str] = field(default_factory=list)
    duration_ms: int | None = None
    error: str = ""


@dataclass
class PendingApprovalViewModel:
    """待审批提示视图模型。"""

    tool_name: str
    reason: str
    invocation_id: str | None = None
    tool_call_id: str | None = None
    arguments: dict[str, object] = field(default_factory=dict)


@dataclass
class SessionListItem:
    """会话列表项。"""

    session_id: str
    title: str
    preview_text: str
    updated_at: datetime
    message_count: int = 0
    is_current: bool = False


@dataclass
class AssistantStreamBuffer:
    """流式助手输出缓冲区。"""

    step_id: str | None = None
    item_id: str = ""
    content: str = ""
    thinking: str = ""
    tool_calls_delta: list[dict] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    finish_reason: str | None = None


@dataclass
class TranscriptItem:
    """统一的转录项模型。"""

    item_id: str
    kind: TranscriptItemKind
    status: TranscriptItemStatus = TranscriptItemStatus.READY
    title: str = ""
    body: str = ""
    source: str = ""
    tool: ToolCallViewModel | None = None
    plan: list[PlanStepViewModel] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    def touch(self) -> None:
        """刷新更新时间。"""
        self.updated_at = utc_now()
