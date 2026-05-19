"""TUI 内嵌审批提示与审批提供者。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.console import Group
from rich.padding import Padding
from rich.text import Text
from textual.widgets import Static

from agent.policy.approvals import (
    ApprovalProvider,
    ApprovalRequest,
    ApprovalResponse,
    InMemoryApprovalStore,
)
from agent.policy.decision import Decision
from agent.tui.models import PendingApprovalViewModel

if TYPE_CHECKING:
    from .app import SpriteTuiApp


def _truncate(text: str, limit: int = 96) -> str:
    """截断展示文本，避免审批提示过长。"""
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 3]}..."


def summarize_arguments(tool_name: str, arguments: dict[str, object]) -> str:
    """将工具参数压缩为适合审批展示的摘要。"""
    if not arguments:
        return ""

    if tool_name == "bash":
        command = str(arguments.get("command") or "").strip()
        if not command:
            return "Run shell command"
        suffix = " [background]" if arguments.get("run_in_background") else ""
        return _truncate(command + suffix)

    if tool_name == "bash_output":
        bash_id = str(arguments.get("bash_id") or "")
        return _truncate(f"Read background shell output: {bash_id}")

    if tool_name == "bash_kill":
        bash_id = str(arguments.get("bash_id") or "")
        return _truncate(f"Terminate background shell: {bash_id}")

    if tool_name == "read_file":
        return _truncate(str(arguments.get("path") or "Read file"))

    preferred_keys = ("path", "file_path", "target_path", "query", "name")
    for key in preferred_keys:
        if key in arguments and arguments[key]:
            return _truncate(str(arguments[key]))

    pairs = [f"{key}={value}" for key, value in arguments.items()]
    return _truncate(", ".join(pairs))


def summarize_reason(tool_name: str, reason: str) -> str:
    """将审批原因压缩为一行说明。"""
    if tool_name == "read_file":
        return "Filesystem read requires confirmation."
    if tool_name in {"write_file", "edit_file"}:
        return "Filesystem write requires confirmation."
    if tool_name == "bash":
        return "Shell access requires confirmation."

    compact = _truncate(reason or "This tool call requires confirmation.")
    if not compact:
        return "This tool call requires confirmation."
    return compact


def build_pending_approval(request: ApprovalRequest) -> PendingApprovalViewModel:
    """将审批请求转换为 TUI 视图模型。"""
    tool_call = request.tool_call
    tool_name = str(tool_call.get("name") or "tool")
    arguments = tool_call.get("arguments")
    normalized_arguments = arguments if isinstance(arguments, dict) else {}
    raw_reason = request.justification or "This tool call requires confirmation."
    reason = summarize_reason(tool_name, raw_reason)
    return PendingApprovalViewModel(
        tool_name=tool_name,
        reason=reason,
        invocation_id=str(tool_call.get("invocation_id") or "") or None,
        tool_call_id=str(tool_call.get("id") or "") or None,
        arguments=normalized_arguments,
    )


class InlineApprovalPrompt(Static):
    """显示在输入区位置的内嵌审批提示。"""

    current_text = ""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.pending: PendingApprovalViewModel | None = None
        self.selected_index = 0
        self.display = False

    def show_prompt(self, pending: PendingApprovalViewModel | None) -> None:
        """显示或隐藏审批提示。"""
        previous_id = self.pending.tool_call_id if self.pending else None
        next_id = pending.tool_call_id if pending else None
        if previous_id != next_id:
            self.selected_index = 0
        self.pending = pending
        self.display = pending is not None
        self._refresh()

    def handle_key(self, key: str) -> tuple[bool, ApprovalResponse | None]:
        """处理审批相关按键。"""
        if self.pending is None:
            return False, None

        if key == "up":
            self.selected_index = (self.selected_index - 1) % 3
            self._refresh()
            return True, None

        if key == "down":
            self.selected_index = (self.selected_index + 1) % 3
            self._refresh()
            return True, None

        if key == "enter":
            return True, self._response_for_index(self.selected_index)

        if key == "y":
            return True, self._response_for_index(0)

        if key == "a":
            return True, self._response_for_index(1)

        if key in {"n", "escape"}:
            return True, self._response_for_index(2)

        return False, None

    def _response_for_index(self, index: int) -> ApprovalResponse:
        """根据选中项返回审批结果。"""
        if index == 0:
            return ApprovalResponse(approved=True)
        if index == 1:
            return ApprovalResponse(approved=True, remember_session=True)
        return ApprovalResponse(approved=False, reason="Tool execution denied by user")

    def _refresh(self) -> None:
        """刷新审批提示渲染。"""
        if self.pending is None:
            self.current_text = ""
            self.display = False
            self.update("")
            return

        title = Text(f"Approve {self.pending.tool_name}?", style="#f9fafb bold")
        detail = Text()
        detail.append(self.pending.reason, style="#9ca3af")

        summary = summarize_arguments(self.pending.tool_name, self.pending.arguments)
        if summary:
            detail.append("\n")
            detail.append(summary, style="#d1d5db")

        options = [
            "Yes, just this once",
            "Yes, allow for this session",
            "No, cancel this tool call",
        ]
        option_lines = Text()
        for index, label in enumerate(options):
            if index:
                option_lines.append("\n")
            prefix = "› " if index == self.selected_index else "  "
            style = "#60a5fa bold" if index == self.selected_index else "#d1d5db"
            if index == 2 and index != self.selected_index:
                style = "#fca5a5"
            option_lines.append(prefix + label, style=style)

        hint = Text("Enter confirm  ↑/↓ move  Y/A/N shortcuts", style="#6b7280")
        renderable = Group(
            title,
            Padding(detail, (0, 2, 0, 2)),
            Padding(option_lines, (0, 2, 0, 2)),
            hint,
        )
        self.current_text = "\n".join(
            [title.plain, detail.plain, "Yes, just this once", "Yes, allow for this session", "No, cancel this tool call"]
        )
        self.update(renderable)


class TuiApprovalProvider(ApprovalProvider):
    """将审批请求桥接到 Textual TUI。"""

    def __init__(self, app: SpriteTuiApp):
        self._app = app
        self._store = InMemoryApprovalStore()

    async def request_approval(self, request: ApprovalRequest) -> ApprovalResponse:
        """显示审批提示并等待用户选择。"""
        tool_name = str(request.tool_call.get("name") or "tool")
        remembered = self._store.get_session_decision(tool_name)
        if remembered == Decision.ALLOW:
            return ApprovalResponse(
                approved=True,
                remember_session=True,
                reason="Previously approved for this session",
            )

        response = await self._app.request_tool_approval(request)
        if response.approved and response.remember_session:
            self._store.remember_session_decision(tool_name, Decision.ALLOW)
        return response

    def clear_session_decisions(self) -> None:
        """清空当前会话审批记忆。"""
        self._store.clear_session()

    async def cancel_pending(self, tool_call_id: str) -> None:
        """当前实现中无需额外取消动作。"""
        del tool_call_id
