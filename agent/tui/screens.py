"""Sprite Textual 屏幕定义。"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.console import Group
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Input, Static

from agent.app.commands import command_menu
from agent.app.init import provider_presets
from agent.config.defaults import DEFAULT_SPRITE_HOME

from .approval import InlineApprovalPrompt
from .composer import (
    ChatComposer,
    CommandList,
    build_slash_suggestions,
    command_suggestions,
)
from .status_bar import RuntimeStatusBar
from .transcript import TranscriptView
from .widgets import SPRITE_LOGO_TEXT

if TYPE_CHECKING:
    from .app import SpriteTuiApp


def _logo_lines() -> tuple[str, ...]:
    """返回像素兔子 logo 行。"""
    return tuple(SPRITE_LOGO_TEXT.splitlines())


def _logo_text(color: str) -> Text:
    """构造指定颜色的 logo。"""
    output = Text()
    for index, line in enumerate(_logo_lines()):
        if index:
            output.append("\n")
        output.append(line, style=color)
    return output


def _init_header() -> Group:
    """构造初始化标题头。"""
    return Group(_logo_text("#d1d5db"), Text(""), Text("Sprite", style="#f3f4f6 bold"))


class ChatScreen(Screen[None]):
    """主聊天界面。"""

    BINDINGS = [
        Binding("pageup", "scroll_transcript_up", "Scroll transcript up", show=False),
        Binding("pagedown", "scroll_transcript_down", "Scroll transcript down", show=False),
        Binding("ctrl+up", "scroll_transcript_up", "Scroll transcript up", show=False),
        Binding("ctrl+down", "scroll_transcript_down", "Scroll transcript down", show=False),
        Binding("ctrl+n", "new_session", "New session", show=False),
        Binding("ctrl+l", "focus_input", "Focus input", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._command_suggestion_index = 0
        self._command_suggestion_query = ""
        self._command_selection_active = False

    def compose(self) -> ComposeResult:
        """构建聊天布局。"""
        yield Vertical(
            TranscriptView(id="transcript-view"),
            RuntimeStatusBar(id="status-bar"),
            InlineApprovalPrompt(id="approval-prompt"),
            ChatComposer(id="chat-composer"),
            id="chat-root",
        )

    def on_mount(self) -> None:
        """首次挂载后刷新状态。"""
        self.refresh_from_state(force_scroll_end=True)
        self.call_after_refresh(self._focus_chat_input)

    def on_input_changed(self, event: Input.Changed) -> None:
        """刷新斜杠命令建议。"""
        if event.input.id != "chat-input":
            return
        app = cast("SpriteTuiApp", self.app)
        app.tui_state.composer_state.input_text = event.value
        self._refresh_command_suggestions(event.value)

    def on_key(self, event: events.Key) -> None:
        """处理审批与命令建议导航。"""
        app = cast("SpriteTuiApp", self.app)
        approval = self.query_one("#approval-prompt", InlineApprovalPrompt)
        handled, response = approval.handle_key(event.key)
        if handled:
            if response is not None:
                app.resolve_tool_approval(response)
            event.prevent_default()
            event.stop()
            return

        input_box = self.query_one("#chat-input", Input)
        if self.focused is not input_box:
            return

        suggestions = build_slash_suggestions(input_box.value, command_menu(), app.tui_state.sessions)
        if not suggestions:
            return

        if event.key == "up":
            self._command_suggestion_index = (self._command_suggestion_index - 1) % len(suggestions)
            self._command_selection_active = True
            self._update_command_list(input_box.value)
            event.prevent_default()
            event.stop()
        elif event.key == "down":
            self._command_suggestion_index = (self._command_suggestion_index + 1) % len(suggestions)
            self._command_selection_active = True
            self._update_command_list(input_box.value)
            event.prevent_default()
            event.stop()
        elif event.key == "tab":
            suggestion = suggestions[self._command_suggestion_index].value
            if input_box.value.strip() != suggestion.strip():
                input_box.value = suggestion
                input_box.cursor_position = len(suggestion)
                self._command_selection_active = False
                self._refresh_command_suggestions(suggestion)
                event.prevent_default()
                event.stop()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        """提交聊天输入。"""
        if event.input.id != "chat-input":
            return
        app = cast("SpriteTuiApp", self.app)
        if app.running or app.tui_state.pending_approval is not None:
            return
        text = self._resolve_submitted_text(event.value.strip())
        if not text:
            return
        event.input.value = ""
        self.query_one("#commands", CommandList).update("")
        self._command_suggestion_query = ""
        self._command_suggestion_index = 0
        self._command_selection_active = False
        await app.handle_chat_input(text)

    def action_scroll_transcript_up(self) -> None:
        """向上滚动 transcript。"""
        self.query_one("#transcript-view", TranscriptView).scroll_page_up(animate=False)

    def action_scroll_transcript_down(self) -> None:
        """向下滚动 transcript。"""
        self.query_one("#transcript-view", TranscriptView).scroll_page_down(animate=False)

    async def action_new_session(self) -> None:
        """快捷键创建会话。"""
        await cast("SpriteTuiApp", self.app).create_new_session()

    def action_focus_input(self) -> None:
        """聚焦输入框。"""
        self._focus_chat_input()

    def refresh_from_state(self, *, force_scroll_end: bool = False) -> None:
        """根据应用状态刷新界面。"""
        app = cast("SpriteTuiApp", self.app)
        transcript = self.query_one("#transcript-view", TranscriptView)
        transcript.update_items(
            app.tui_state.transcript_items,
            welcome_text=self._welcome_text(),
            force_scroll_end=force_scroll_end,
        )

        approval = self.query_one("#approval-prompt", InlineApprovalPrompt)
        approval.show_prompt(app.tui_state.pending_approval)
        composer = self.query_one("#chat-composer", ChatComposer)
        composer.display = app.tui_state.pending_approval is None

        status = self.query_one("#status-bar", RuntimeStatusBar)
        status.update_status(
            app.tui_state.status_primary,
            app.tui_state.status_secondary,
            app.tui_state.runtime_hints,
        )

        input_box = self.query_one("#chat-input", Input)
        input_box.disabled = app.running or app.tui_state.pending_approval is not None
        if not input_box.disabled:
            input_box.placeholder = ""
            self.call_after_refresh(self._focus_chat_input)

    def _focus_chat_input(self) -> None:
        """将焦点恢复到聊天输入框。"""
        input_box = self.query_one("#chat-input", Input)
        input_box.focus()
        input_box.cursor_position = len(input_box.value)

    def _refresh_command_suggestions(self, query: str) -> None:
        """增量刷新命令建议。"""
        if query != self._command_suggestion_query:
            self._command_suggestion_query = query
            self._command_suggestion_index = 0
            self._command_selection_active = False
        self._update_command_list(query)

    def _resolve_submitted_text(self, query: str) -> str:
        """根据当前建议列表决定回车执行内容。"""
        if not query.startswith("/"):
            return query

        suggestions = build_slash_suggestions(query, command_menu(), cast("SpriteTuiApp", self.app).tui_state.sessions)
        if suggestions and self._command_selection_active:
            return suggestions[self._command_suggestion_index].value
        return query

    def _update_command_list(self, query: str) -> None:
        """更新命令建议列表。"""
        suggestions = build_slash_suggestions(query, command_menu(), cast("SpriteTuiApp", self.app).tui_state.sessions)
        if not suggestions:
            self._command_suggestion_index = 0
        else:
            self._command_suggestion_index %= len(suggestions)
        self.query_one("#commands", CommandList).update(
            command_suggestions(
                query,
                command_menu(),
                self._command_suggestion_index,
                sessions=cast("SpriteTuiApp", self.app).tui_state.sessions,
            )
        )

    def _welcome_text(self) -> str:
        """返回欢迎页文本。"""
        app = cast("SpriteTuiApp", self.app)
        bundle = app.bundle
        if bundle is None:
            return "\n".join(f"rabbit:mono:{line}" for line in _logo_lines()) + "\n\nSprite\n\nLoading runtime..."

        lines = [
            *(f"rabbit:blue:{line}" for line in _logo_lines()),
            "",
            "Sprite",
            "",
            f"Provider  {bundle.context.config.llm.provider.value}",
            f"Model     {bundle.context.config.llm.model}",
            f"Home      {bundle.context.config.home_dir}",
            f"Workspace {bundle.paths.workspace_dir}",
        ]
        if not getattr(app, "_startup_mode", False):
            current_session = app.tui_state.selected_session_id or "n/a"
            lines.append(f"Session   {current_session[:8]}")
        return "\n".join(lines)


class InitScreen(Screen[None]):
    """初始化界面。"""

    BINDINGS = [
        Binding("up", "provider_up", "Previous provider", show=False),
        Binding("down", "provider_down", "Next provider", show=False),
    ]

    def __init__(self, reason: str | None = None):
        super().__init__()
        self.reason = reason or "Sprite needs initialization before use."
        self.step = "home"
        self.home = str(DEFAULT_SPRITE_HOME)
        self.provider_index = 0
        self.selected_model = ""
        self.presets = provider_presets()

    def compose(self) -> ComposeResult:
        """渲染初始化表单。"""
        yield Vertical(
            Static(id="init-title"),
            Static(id="init-body"),
            Input(id="init-input"),
            RuntimeStatusBar(id="init-status"),
            id="init-root",
        )

    def on_mount(self) -> None:
        """首次挂载后刷新。"""
        self._refresh()
        self.query_one("#init-input", Input).focus()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        """响应初始化输入。"""
        if event.input.id != "init-input":
            return
        value = event.value.strip()
        event.input.value = ""

        if self.step == "home":
            self.home = value or str(DEFAULT_SPRITE_HOME)
            self.step = "provider"
        elif self.step == "provider":
            preset = self.presets[self.provider_index]
            self.selected_model = preset.default_model
            self.step = "model"
            event.input.value = self.selected_model
        elif self.step == "model":
            if value:
                self.selected_model = value
            self.step = "api_key"
        elif self.step == "api_key":
            await cast("SpriteTuiApp", self.app).complete_initialization(
                home_dir=Path(self.home),
                preset_id=self.presets[self.provider_index].id,
                model=self.selected_model,
                api_key=value,
            )
            return

        self._refresh()

    def action_provider_up(self) -> None:
        """上移提供商选择。"""
        if self.step == "provider" and self.provider_index > 0:
            self.provider_index -= 1
            self._refresh()

    def action_provider_down(self) -> None:
        """下移提供商选择。"""
        if self.step == "provider" and self.provider_index + 1 < len(self.presets):
            self.provider_index += 1
            self._refresh()

    def _refresh(self) -> None:
        """刷新初始化界面内容。"""
        title = self.query_one("#init-title", Static)
        body = self.query_one("#init-body", Static)
        input_box = self.query_one("#init-input", Input)
        status = self.query_one("#init-status", RuntimeStatusBar)

        title.update(_init_header())
        input_box.password = False
        status.update_status(self.reason)

        if self.step == "home":
            body.update("Input Sprite home. A trailing .sprite directory will be created automatically if needed.")
            input_box.placeholder = str(DEFAULT_SPRITE_HOME)
        elif self.step == "provider":
            lines = []
            for index, preset in enumerate(self.presets):
                marker = ">" if index == self.provider_index else " "
                lines.append(f"{marker} {preset.label}  ({preset.provider}, {preset.default_model})")
            body.update("Use Up/Down to choose the provider, then press Enter.\n\n" + "\n".join(lines))
            input_box.placeholder = "Press Enter to confirm the provider"
        elif self.step == "model":
            body.update("Input the model name.")
            input_box.placeholder = self.selected_model
        elif self.step == "api_key":
            body.update("Input the API key.")
            input_box.password = True
            input_box.placeholder = ""
