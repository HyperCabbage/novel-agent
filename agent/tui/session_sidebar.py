"""会话侧栏组件。"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from agent.tui.models import SessionListItem


def _session_prompt(item: SessionListItem) -> str:
    """生成单条会话显示文本。"""
    marker = "* " if item.is_current else "  "
    return f"{marker}{item.title}\n  {item.session_id[:8]}  {item.message_count} msg"


class SessionSidebar(Vertical):
    """多会话侧栏。"""

    def compose(self) -> ComposeResult:
        """渲染会话列表与操作按钮。"""
        yield Static("Sessions", id="session-title")
        yield OptionList(id="session-list")
        yield Horizontal(
            Button("New", id="session-new", variant="primary"),
            Button("Delete", id="session-delete", variant="default"),
            id="session-actions",
        )

    def update_sessions(self, sessions: list[SessionListItem]) -> None:
        """刷新会话列表。"""
        option_list = self.query_one("#session-list", OptionList)
        options = [Option(_session_prompt(item), id=item.session_id) for item in sessions]
        option_list.clear_options()
        if options:
            option_list.add_options(options)
            current_index = next((index for index, item in enumerate(sessions) if item.is_current), 0)
            option_list.highlighted = current_index
