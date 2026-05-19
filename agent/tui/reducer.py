"""TUI 状态归约器。"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime

from agent.core.types import AgentEvent, AgentEventType, Message, ToolCall
from agent.session.models import SessionMeta
from agent.tui.models import (
    AssistantStreamBuffer,
    PendingApprovalViewModel,
    PlanStepViewModel,
    SessionListItem,
    ToolCallState,
    ToolCallViewModel,
    TranscriptItem,
    TranscriptItemKind,
    TranscriptItemStatus,
)
from agent.tui.state import TuiState

ACTIVITY_WORDS = ("Plotting", "Thinking", "Scheming", "Brewing", "Working", "Vibing")


def _item_id(prefix: str) -> str:
    """生成稳定的转录项 ID。"""
    return f"{prefix}_{uuid.uuid4().hex}"


def _truncate(text: str, limit: int = 320) -> str:
    """截断长文本，避免转录区过度膨胀。"""
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 3]}..."


def _json_preview(arguments: object) -> str:
    """将参数压缩为单行预览。"""
    if not arguments:
        return ""
    try:
        return _truncate(json.dumps(arguments, ensure_ascii=False, sort_keys=True))
    except TypeError:
        return _truncate(str(arguments))


def _tool_state_from_result(content: str, error: str) -> ToolCallState:
    """根据工具结果推断状态。"""
    reason = error or content
    if reason and "approval" in reason.lower():
        return ToolCallState.APPROVAL_REQUIRED
    if error or content.startswith("Error:"):
        return ToolCallState.ERROR
    return ToolCallState.SUCCESS


def _parse_line_range(content: str) -> tuple[int, int] | None:
    """从 read_file 输出中提取行号范围。"""
    numbers: list[int] = []
    for line in content.splitlines():
        match = re.match(r"^\s*(\d+)\|", line)
        if match:
            numbers.append(int(match.group(1)))
    if not numbers:
        return None
    return numbers[0], numbers[-1]


def _detail_lines_from_text(content: str, error: str, *, limit: int = 3) -> list[str]:
    """从结果文本提取结构化明细。"""
    raw = error or content
    if not raw:
        return []
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if not lines:
        return [_truncate(raw)]
    return [_truncate(line, 160) for line in lines[:limit]]


def _build_tool_summary(
    *,
    tool_name: str,
    arguments: dict[str, object],
    content: str,
    error: str,
) -> tuple[str, str, list[str]]:
    """为工具调用构造结构化摘要。"""
    if tool_name == "bash":
        command = str(arguments.get("command") or "").strip()
        request_line = command or "shell command"
        detail_lines = _detail_lines_from_text(content, error, limit=4)
        return "shell", _truncate(request_line, 140), detail_lines

    if tool_name == "bash_output":
        bash_id = str(arguments.get("bash_id") or "").strip()
        request_line = bash_id or "background shell"
        return "shell_output", request_line, _detail_lines_from_text(content, error, limit=4)

    if tool_name == "bash_kill":
        bash_id = str(arguments.get("bash_id") or "").strip()
        request_line = bash_id or "background shell"
        return "shell_kill", request_line, _detail_lines_from_text(content, error, limit=4)

    if tool_name == "read_file":
        path = str(arguments.get("path") or "").strip()
        detail_lines: list[str] = []
        line_range = _parse_line_range(content)
        if line_range is not None:
            start, end = line_range
            detail_lines.append(f"lines {start}-{end}")
        extra_lines = _detail_lines_from_text(content, error, limit=2)
        if error or (not detail_lines and extra_lines):
            detail_lines = extra_lines
        return "filesystem_read", path or "file", detail_lines

    if tool_name in {"write_file", "edit_file"}:
        path = str(arguments.get("path") or "").strip()
        kind = "filesystem_write" if tool_name == "write_file" else "filesystem_edit"
        return kind, path or "file", _detail_lines_from_text(content, error, limit=2)

    if tool_name == "record_memory":
        request_line = str(arguments.get("content") or "").strip() or "record memory"
        category = str(arguments.get("category") or "general").strip()
        details = [f"category {category}"]
        if error or content:
            details.extend(_detail_lines_from_text(content, error, limit=1))
        return "memory_write", _truncate(request_line, 140), details[:2]

    if tool_name == "recall_memory":
        category = str(arguments.get("category") or "").strip()
        request_line = category or "recent memories"
        return "memory_read", request_line, _detail_lines_from_text(content, error, limit=3)

    if tool_name == "get_skill":
        skill_name = str(arguments.get("skill_name") or "").strip()
        request_line = skill_name or "available skills"
        return "skill", request_line, _detail_lines_from_text(content, error, limit=2)

    for key in ("path", "file_path", "target_path", "query", "name"):
        value = arguments.get(key)
        if value:
            return "generic", _truncate(str(value), 140), _detail_lines_from_text(content, error, limit=3)

    return "generic", _json_preview(arguments) or tool_name, _detail_lines_from_text(content, error, limit=3)


class TuiStateReducer:
    """把运行时事件映射为 TUI 状态。"""

    def __init__(self, state: TuiState | None = None) -> None:
        self.state = state or TuiState()
        self._tool_item_by_call_id: dict[str, str] = {}
        self._context_compaction_item_id: str | None = None
        self._activity_index = 0

    def replace_history(self, messages: list[Message]) -> None:
        """使用历史消息重建转录区。"""
        self.state.transcript_items.clear()
        self.state.active_stream = None
        self.state.active_tool_invocations.clear()
        self.state.pending_approval = None
        self._tool_item_by_call_id.clear()
        self._context_compaction_item_id = None

        for message in messages:
            self._ingest_message(message)

    def load_sessions(self, sessions: list[SessionMeta], current_session_id: str | None) -> None:
        """刷新会话列表快照。"""
        self.state.sessions = [
            SessionListItem(
                session_id=session.session_id,
                title=session.title or session.preview_text or session.session_id[:8],
                preview_text=session.preview_text or session.title or session.session_id[:8],
                updated_at=session.updated_at,
                message_count=session.message_count,
                is_current=session.session_id == current_session_id,
            )
            for session in sessions
        ]
        self.state.selected_session_id = current_session_id

    def add_user_message(self, content: str) -> None:
        """向转录区追加用户消息。"""
        self._append_item(
            TranscriptItem(
                item_id=_item_id("user"),
                kind=TranscriptItemKind.USER_MESSAGE,
                title="You",
                body=content,
                source=content,
            )
        )
        self._begin_activity()
        self.state.turn_started_at = datetime.now()
        self.state.status_secondary = "Waiting for model response"
        self.state.pending_approval = None
        self.state.turn_tool_count = 0
        self.state.turn_tool_errors = 0

    def add_command_result(self, command: str, body: str) -> None:
        """追加命令结果。"""
        self._append_item(
            TranscriptItem(
                item_id=_item_id("command"),
                kind=TranscriptItemKind.COMMAND_RESULT,
                title=command,
                body=body,
                source=body,
            )
        )
        self.state.status_primary = "Ready"
        self.state.status_secondary = f"Command finished: {command}"

    def request_approval(
        self,
        *,
        tool_call_id: str,
        tool_name: str,
        reason: str,
        arguments: dict[str, object] | None = None,
        invocation_id: str | None = None,
    ) -> None:
        """将工具调用切换到待审批状态。"""
        self._ensure_activity()
        item_id = self._tool_item_by_call_id.get(tool_call_id)
        item = self._get_item(item_id) if item_id else None
        normalized_arguments = arguments or {}
        if item is not None and item.tool is not None:
            item.tool.state = ToolCallState.APPROVAL_REQUIRED
            item.tool.invocation_id = invocation_id or item.tool.invocation_id
            item.tool.arguments = normalized_arguments
            item.tool.summary_kind, item.tool.request_line, item.tool.detail_lines = _build_tool_summary(
                tool_name=item.tool.tool_name,
                arguments=normalized_arguments,
                content="",
                error=reason,
            )
            item.status = TranscriptItemStatus.BLOCKED
            item.touch()
        self.state.pending_approval = PendingApprovalViewModel(
            tool_name=tool_name,
            reason=reason,
            invocation_id=invocation_id,
            tool_call_id=tool_call_id,
            arguments=normalized_arguments,
        )
        self.state.status_secondary = f"Waiting for approval: {tool_name}"

    def resolve_pending_approval(
        self,
        *,
        tool_call_id: str,
        approved: bool,
        remember_session: bool = False,
    ) -> None:
        """清理待审批状态，并在批准后恢复工具单元。"""
        item_id = self._tool_item_by_call_id.get(tool_call_id)
        item = self._get_item(item_id) if item_id else None
        if item is not None and item.tool is not None and approved:
            item.tool.state = ToolCallState.RUNNING
            item.tool.detail_lines = []
            item.status = TranscriptItemStatus.RUNNING
            item.touch()
            scope = " for this session" if remember_session else ""
            self.state.status_secondary = f"Approved {item.tool.tool_name}{scope}"
        self.state.pending_approval = None

    def add_plan(self, steps: list[PlanStepViewModel], *, updated: bool = False, title: str = "Plan") -> None:
        """追加计划项。"""
        self._append_item(
            TranscriptItem(
                item_id=_item_id("plan"),
                kind=TranscriptItemKind.PLAN_UPDATE if updated else TranscriptItemKind.PLAN_PROPOSED,
                title=title,
                plan=steps,
            )
        )

    def apply_event(self, event: AgentEvent) -> None:
        """消费单个运行时事件。"""
        if event.type == AgentEventType.STEP_STARTED:
            self._ensure_activity()
            self.state.status_secondary = event.content or "Working"
            return

        if event.type == AgentEventType.STEP_COMPLETED:
            elapsed = event.data.get("elapsed")
            self.state.last_step_elapsed_ms = int(elapsed) if isinstance(elapsed, (int, float)) else None
            if self.state.last_step_elapsed_ms is not None:
                self.state.status_secondary = f"Step completed in {self.state.last_step_elapsed_ms} ms"
            return

        if event.type == AgentEventType.STREAMING_STARTED:
            self._ensure_activity()
            self.state.active_stream = AssistantStreamBuffer(
                step_id=str(event.data.get("step_id") or ""),
                item_id=_item_id("assistant_stream"),
            )
            self.state.status_secondary = ""
            return

        if event.type == AgentEventType.STREAMING_CONTENT_DELTA:
            stream = self._ensure_stream()
            stream.content += event.content
            item = self._get_or_create_stream_item(stream.item_id)
            item.body = stream.content
            item.source = stream.content
            item.status = TranscriptItemStatus.STREAMING
            item.touch()
            return

        if event.type == AgentEventType.STREAMING_THINKING_DELTA:
            self._ensure_stream()
            self._ensure_activity()
            return

        if event.type == AgentEventType.STREAMING_TOOL_CALLS_DELTA:
            stream = self._ensure_stream()
            delta = event.data.get("tool_calls_delta")
            if isinstance(delta, list):
                stream.tool_calls_delta.extend(delta)
            return

        if event.type == AgentEventType.STREAMING_USAGE:
            stream = self._ensure_stream()
            usage = event.data.get("usage")
            if isinstance(usage, dict):
                stream.usage = {key: int(value) for key, value in usage.items() if isinstance(value, int)}
            return

        if event.type == AgentEventType.STREAMING_FINISHED:
            self._finalize_stream(event)
            return

        if event.type == AgentEventType.THINKING and event.content:
            self._ensure_activity()
            return

        if event.type == AgentEventType.ASSISTANT_MESSAGE and event.content:
            self._append_item(
                TranscriptItem(
                    item_id=_item_id("assistant"),
                    kind=TranscriptItemKind.ASSISTANT_FINAL,
                    title="Sprite",
                    body=event.content,
                    source=event.content,
                )
            )
            self.state.status_secondary = "Assistant response received"
            return

        if event.type == AgentEventType.TOOL_CALL:
            self._ensure_activity()
            self._upsert_tool_call(event)
            return

        if event.type == AgentEventType.TOOL_RESULT:
            self._apply_tool_result(event)
            return

        if event.type == AgentEventType.SUMMARY_STARTED:
            self._ensure_activity()
            self._upsert_context_compaction_item(
                title="Automatically compacting context",
                status=TranscriptItemStatus.RUNNING,
            )
            self.state.status_secondary = "Automatically compacting context"
            return

        if event.type == AgentEventType.SUMMARY_COMPLETED:
            status = TranscriptItemStatus.SUCCESS if event.data.get("success", True) else TranscriptItemStatus.ERROR
            self._upsert_context_compaction_item(
                title="Context compacted",
                status=status,
            )
            self.state.status_secondary = "Context compacted"
            return

        if event.type == AgentEventType.CANCELLED:
            self.state.running = False
            self.state.status_primary = "Cancelled"
            self.state.status_secondary = ""
            return

        if event.type == AgentEventType.ERROR:
            self._append_item(
                TranscriptItem(
                    item_id=_item_id("error"),
                    kind=TranscriptItemKind.ERROR,
                    status=TranscriptItemStatus.ERROR,
                    title="Error",
                    body=event.content,
                    source=event.content,
                )
            )
            self.state.status_primary = "Error"
            self.state.status_secondary = event.content
            return

        if event.type == AgentEventType.DONE:
            self._finalize_stream(event)
            self.state.running = False
            success = bool(event.data.get("success"))
            self.state.status_primary = "Ready" if success else "Stopped"
            self.state.status_secondary = ""
            return

    def _ingest_message(self, message: Message) -> None:
        """把历史消息映射为转录项。"""
        if message.role == "system":
            return

        if message.role == "user":
            content = message.content if isinstance(message.content, str) else str(message.content)
            if content.startswith("[Assistant Execution Summary]"):
                self._upsert_context_compaction_item(
                    title="Context compacted",
                    status=TranscriptItemStatus.SUCCESS,
                )
                return

            self._append_item(
                TranscriptItem(
                    item_id=_item_id("user"),
                    kind=TranscriptItemKind.USER_MESSAGE,
                    title="You",
                    body=content,
                    source=content,
                )
            )
            return

        if message.role == "assistant":
            content = message.content if isinstance(message.content, str) else str(message.content)
            if content:
                self._append_item(
                    TranscriptItem(
                        item_id=_item_id("assistant"),
                        kind=TranscriptItemKind.ASSISTANT_FINAL,
                        title="Sprite",
                        body=content,
                        source=content,
                    )
                )

            if message.tool_calls:
                for tool_call in message.tool_calls:
                    self._append_historical_tool_call(tool_call)
            return

        if message.role == "tool":
            content = message.content if isinstance(message.content, str) else str(message.content)
            tool_call_id = message.tool_call_id or ""
            item_id = self._tool_item_by_call_id.get(tool_call_id)
            item = self._get_item(item_id) if item_id else None

            if item is None or item.tool is None:
                arguments: dict[str, object] = {}
                summary_kind, request_line, detail_lines = _build_tool_summary(
                    tool_name=message.name or "tool",
                    arguments=arguments,
                    content=content,
                    error="",
                )
                tool_model = ToolCallViewModel(
                    tool_name=message.name or "tool",
                    tool_call_id=tool_call_id or None,
                    state=_tool_state_from_result(content, ""),
                    summary_kind=summary_kind,
                    request_line=request_line,
                    detail_lines=detail_lines,
                    error="" if not content.startswith("Error:") else content.removeprefix("Error:").strip(),
                )
                self._append_item(
                    TranscriptItem(
                        item_id=_item_id("tool"),
                        kind=TranscriptItemKind.TOOL_CALL,
                        status=TranscriptItemStatus.SUCCESS,
                        title=tool_model.tool_name,
                        tool=tool_model,
                    )
                )
                return

            self._apply_tool_summary(
                item.tool,
                content=content,
                error="" if not content.startswith("Error:") else content.removeprefix("Error:").strip(),
            )
            item.status = (
                TranscriptItemStatus.SUCCESS
                if item.tool.state == ToolCallState.SUCCESS
                else TranscriptItemStatus.ERROR
            )
            item.touch()

    def _append_historical_tool_call(self, tool_call: ToolCall) -> None:
        """重建历史工具调用项。"""
        summary_kind, request_line, detail_lines = _build_tool_summary(
            tool_name=tool_call.function.name,
            arguments=tool_call.function.arguments,
            content="",
            error="",
        )
        tool_model = ToolCallViewModel(
            tool_name=tool_call.function.name,
            tool_call_id=tool_call.id,
            arguments=tool_call.function.arguments,
            state=ToolCallState.RUNNING,
            summary_kind=summary_kind,
            request_line=request_line,
            detail_lines=detail_lines,
        )
        item = TranscriptItem(
            item_id=_item_id("tool"),
            kind=TranscriptItemKind.TOOL_CALL,
            status=TranscriptItemStatus.RUNNING,
            title=tool_model.tool_name,
            tool=tool_model,
        )
        self._append_item(item)
        self._tool_item_by_call_id[tool_call.id] = item.item_id

    def _upsert_tool_call(self, event: AgentEvent) -> None:
        """写入工具调用开始项。"""
        self._finalize_stream(event)

        tool_call_id = str(event.data.get("tool_call_id") or "")
        invocation_id = str(event.data.get("invocation_id") or "") or None
        tool_name = str(event.data.get("name") or event.content or "tool")
        arguments = event.data.get("arguments") if isinstance(event.data.get("arguments"), dict) else {}
        summary_kind, request_line, detail_lines = _build_tool_summary(
            tool_name=tool_name,
            arguments=arguments,
            content="",
            error="",
        )
        tool_model = ToolCallViewModel(
            tool_name=tool_name,
            invocation_id=invocation_id,
            tool_call_id=tool_call_id or None,
            arguments=arguments,
            state=ToolCallState.RUNNING,
            summary_kind=summary_kind,
            request_line=request_line,
            detail_lines=detail_lines,
        )
        self.state.active_tool_invocations[tool_call_id] = tool_model

        item = TranscriptItem(
            item_id=_item_id("tool"),
            kind=TranscriptItemKind.TOOL_CALL,
            status=TranscriptItemStatus.RUNNING,
            title=tool_name,
            tool=tool_model,
        )
        self._append_item(item)
        self._tool_item_by_call_id[tool_call_id] = item.item_id
        self.state.turn_tool_count += 1
        self.state.status_secondary = f"Running tool: {tool_name}"

    def _apply_tool_result(self, event: AgentEvent) -> None:
        """写入工具调用结果。"""
        tool_call_id = str(event.data.get("tool_call_id") or "")
        item_id = self._tool_item_by_call_id.get(tool_call_id)
        item = self._get_item(item_id) if item_id else None
        if item is None or item.tool is None:
            return

        content = event.content
        error = str(event.data.get("error") or "")
        self._apply_tool_summary(item.tool, content=content, error=error)
        if item.tool.state == ToolCallState.SUCCESS:
            item.status = TranscriptItemStatus.SUCCESS
        elif item.tool.state == ToolCallState.APPROVAL_REQUIRED:
            item.status = TranscriptItemStatus.BLOCKED
            self.state.pending_approval = PendingApprovalViewModel(
                tool_name=item.tool.tool_name,
                reason=error or content,
                invocation_id=item.tool.invocation_id,
                tool_call_id=item.tool.tool_call_id,
                arguments=item.tool.arguments,
            )
            self.state.turn_tool_errors += 1
        else:
            item.status = TranscriptItemStatus.ERROR
            self.state.turn_tool_errors += 1
        item.touch()
        self.state.status_secondary = f"Tool finished: {item.tool.tool_name}"

    def _apply_tool_summary(self, tool: ToolCallViewModel, *, content: str, error: str) -> None:
        """刷新工具摘要字段。"""
        tool.error = error
        tool.state = _tool_state_from_result(content, error)
        tool.summary_kind, tool.request_line, tool.detail_lines = _build_tool_summary(
            tool_name=tool.tool_name,
            arguments=tool.arguments,
            content=content,
            error=error,
        )

    def _upsert_context_compaction_item(self, *, title: str, status: TranscriptItemStatus) -> None:
        """创建或更新上下文压缩标记。"""
        item = self._get_item(self._context_compaction_item_id)
        if item is None or (
            status == TranscriptItemStatus.RUNNING and item.status != TranscriptItemStatus.RUNNING
        ):
            item = TranscriptItem(
                item_id=_item_id("context_compacted"),
                kind=TranscriptItemKind.CONTEXT_COMPACTED,
                status=status,
                title=title,
                metadata={"animation_phase": 0, "animation_direction": 1},
            )
            self._append_item(item)
            self._context_compaction_item_id = item.item_id
            return

        item.status = status
        item.title = title
        item.touch()

    def _ensure_stream(self) -> AssistantStreamBuffer:
        """确保存在活动流缓冲区。"""
        if self.state.active_stream is None:
            self.state.active_stream = AssistantStreamBuffer(item_id=_item_id("assistant_stream"))
        return self.state.active_stream

    def _get_or_create_stream_item(self, item_id: str) -> TranscriptItem:
        """获取或创建活动流转录项。"""
        item = self._get_item(item_id)
        if item is not None:
            return item
        item = TranscriptItem(
            item_id=item_id,
            kind=TranscriptItemKind.ASSISTANT_STREAM,
            status=TranscriptItemStatus.STREAMING,
            title="Sprite",
        )
        self._append_item(item)
        return item

    def _finalize_stream(self, event: AgentEvent | None = None) -> None:
        """把活动流固化为最终转录项。"""
        stream = self.state.active_stream
        if stream is None:
            return

        if event is not None:
            finish_reason = event.data.get("finish_reason")
            if isinstance(finish_reason, str):
                stream.finish_reason = finish_reason

        if self._get_item(stream.item_id) is not None:
            self.state.transcript_items = [
                transcript_item
                for transcript_item in self.state.transcript_items
                if transcript_item.item_id != stream.item_id
            ]

        if stream.content:
            self._append_item(
                TranscriptItem(
                    item_id=_item_id("assistant"),
                    kind=TranscriptItemKind.ASSISTANT_FINAL,
                    status=TranscriptItemStatus.READY,
                    title="Sprite",
                    body=stream.content,
                    source=stream.content,
                )
            )

        self.state.active_stream = None

    def _append_item(self, item: TranscriptItem) -> None:
        """向转录区追加一个项。"""
        self.state.transcript_items.append(item)

    def _begin_activity(self) -> None:
        """开始一轮工作并选择状态词。"""
        self.state.running = True
        self.state.status_primary = ACTIVITY_WORDS[self._activity_index % len(ACTIVITY_WORDS)]
        self._activity_index += 1

    def _ensure_activity(self) -> None:
        """确保当前处于工作态。"""
        if not self.state.running or not self.state.status_primary or self.state.status_primary == "Ready":
            self._begin_activity()

    def _get_item(self, item_id: str | None) -> TranscriptItem | None:
        """按 ID 查找转录项。"""
        if item_id is None:
            return None
        for item in self.state.transcript_items:
            if item.item_id == item_id:
                return item
        return None
