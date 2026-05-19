"""输入区与命令补全组件。"""

from __future__ import annotations

from dataclasses import dataclass

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, Static

from agent.app.commands import CommandSpec
from agent.tui.models import SessionListItem

APPROVAL_OPTIONS = (
    ("default", "Follow config default"),
    ("on-request", "Prompt for ASK_USER tools"),
    ("never", "Auto-allow ASK_USER tools"),
)


@dataclass(frozen=True)
class SlashSuggestion:
    """Slash 建议项。"""

    value: str
    label: str


class CommandList(Static):
    """命令建议列表。"""

    current_text = ""

    def update(self, renderable: object = "") -> None:
        """更新建议内容并保留纯文本副本。"""
        self.current_text = renderable.plain if isinstance(renderable, Text) else str(renderable)
        super().update(renderable)


def build_slash_suggestions(
    query: str,
    commands: tuple[CommandSpec, ...],
    sessions: list[SessionListItem] | None = None,
) -> list[SlashSuggestion]:
    """根据输入构建 slash 建议。"""
    if not query.startswith("/"):
        return []

    sessions = sessions or []
    if query.startswith("/session"):
        return _session_suggestions(query, sessions)
    if query.startswith("/approvals"):
        return _approval_suggestions(query)

    command_part = query.split(maxsplit=1)[0]
    return [
        SlashSuggestion(value=command.name, label=f"{command.name}  {command.description}")
        for command in commands
        if command.name.startswith(command_part)
    ]


def command_suggestions(
    query: str,
    commands: tuple[CommandSpec, ...],
    selected_index: int = 0,
    sessions: list[SessionListItem] | None = None,
) -> Text | str:
    """根据输入生成命令建议文本。"""
    suggestions = build_slash_suggestions(query, commands, sessions=sessions)
    if not suggestions:
        return ""

    selected_index = max(0, min(selected_index, len(suggestions) - 1))
    output = Text()
    for index, suggestion in enumerate(suggestions):
        if index:
            output.append("\n")
        style = "reverse" if index == selected_index else ""
        output.append(suggestion.label, style=style)
    return output


def _approval_suggestions(query: str) -> list[SlashSuggestion]:
    """构建 /approvals 建议。"""
    if query in {"/approvals", "/approvals "}:
        return [
            SlashSuggestion(value="/approvals", label="/approvals  Show current approval mode"),
            *[
                SlashSuggestion(
                    value=f"/approvals {mode}",
                    label=f"/approvals {mode}  {description}",
                )
                for mode, description in APPROVAL_OPTIONS
            ],
        ]

    return [
        SlashSuggestion(value=f"/approvals {mode}", label=f"/approvals {mode}  {description}")
        for mode, description in APPROVAL_OPTIONS
        if f"/approvals {mode}".startswith(query)
    ]


def _session_suggestions(query: str, sessions: list[SessionListItem]) -> list[SlashSuggestion]:
    """构建 /session 建议。"""
    command_suggestions = [
        SlashSuggestion(value="/session new", label="/session new  Create session"),
        SlashSuggestion(value="/session list", label="/session list  List sessions"),
    ]

    if query in {"/session", "/session "}:
        session_switches = _session_switch_suggestions(sessions)
        if session_switches:
            return session_switches + command_suggestions
        return command_suggestions

    parts = query.split()
    if len(parts) == 1:
        return [suggestion for suggestion in session_prefix_suggestions() if suggestion.value.startswith(query)]

    subcommand = parts[1]
    if len(parts) == 2 and not query.endswith(" "):
        return [
            suggestion
            for suggestion in session_prefix_suggestions()
            if suggestion.value.startswith(f"/session {subcommand}")
        ]

    if subcommand == "switch":
        prefix = parts[2] if len(parts) >= 3 else ""
        return _session_switch_suggestions(sessions, prefix=prefix)

    if subcommand in {"info", "delete"}:
        prefix = parts[2] if len(parts) >= 3 else ""
        return _session_action_suggestions(sessions, subcommand, prefix=prefix)

    return []


def session_prefix_suggestions() -> list[SlashSuggestion]:
    """返回 /session 子命令建议。"""
    return [
        SlashSuggestion(value="/session switch ", label="/session switch  Resume session"),
        SlashSuggestion(value="/session new", label="/session new  Create session"),
        SlashSuggestion(value="/session list", label="/session list  List sessions"),
        SlashSuggestion(value="/session info ", label="/session info  Session info"),
        SlashSuggestion(value="/session delete ", label="/session delete  Delete session"),
    ]


def _session_label(command_name: str, session: SessionListItem) -> str:
    """构建会话建议展示文本。"""
    preview = session.preview_text or session.title or session.session_id[:8]
    current = "  current" if session.is_current else ""
    return f"{command_name}  {preview} ({session.message_count} msg){current}"


def _session_switch_suggestions(sessions: list[SessionListItem], prefix: str = "") -> list[SlashSuggestion]:
    """构建会话切换建议。"""
    suggestions: list[SlashSuggestion] = []
    for session in sessions:
        if prefix and not session.session_id.startswith(prefix):
            continue
        value = f"/session switch {session.session_id}"
        suggestions.append(SlashSuggestion(value=value, label=_session_label("/session switch", session)))
    return suggestions


def _session_action_suggestions(
    sessions: list[SessionListItem],
    subcommand: str,
    *,
    prefix: str = "",
) -> list[SlashSuggestion]:
    """构建 info/delete 建议。"""
    suggestions: list[SlashSuggestion] = []
    for session in sessions:
        if prefix and not session.session_id.startswith(prefix):
            continue
        value = f"/session {subcommand} {session.session_id}"
        suggestions.append(SlashSuggestion(value=value, label=_session_label(f"/session {subcommand}", session)))
    return suggestions


class ChatComposer(Vertical):
    """聊天输入区。"""

    def compose(self) -> ComposeResult:
        """渲染输入框与命令建议。"""
        yield Horizontal(
            Static(">", id="input-prefix"),
            Input(placeholder="", id="chat-input", compact=True),
            id="input-row",
        )
        yield CommandList(id="commands")
