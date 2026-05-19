"""Sprite Textual TUI 入口。"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from textual.app import App, ScreenStackError

from agent.app.commands import handle_app_command
from agent.app.init import initialize_sprite_home
from agent.app.runtime import RuntimeBundle, build_runtime
from agent.config.loader import get_profile_config_path
from agent.core.types import AgentEvent, AgentEventType
from agent.policy.approvals import ApprovalRequest, ApprovalResponse
from agent.tui.models import TranscriptItemKind, TranscriptItemStatus
from agent.tui.reducer import TuiStateReducer
from agent.tui.state import TuiState

from .approval import TuiApprovalProvider, build_pending_approval
from .screens import ChatScreen, InitScreen
from .widgets import format_command_result

MINIMAX_CONTEXT_WINDOW = 204800


def _configure_windows_console_utf8() -> None:
    """在 Windows 控制台上切换到 UTF-8。"""
    if os.name != "nt":
        return

    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleCP(65001)
        kernel32.SetConsoleOutputCP(65001)
    except Exception:
        pass

    for stream_name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            continue


def create_argument_parser() -> argparse.ArgumentParser:
    """创建命令行参数解析器。"""
    parser = argparse.ArgumentParser(prog="sprite", description="Sprite AI Agent TUI")
    parser.add_argument("--config", type=str, help="Path to configuration file")
    parser.add_argument("--session", type=str, help="Session ID to restore")
    return parser


class SpriteTuiApp(App[None]):
    """Sprite Textual 应用。"""

    TITLE = "Sprite"
    CSS = """
    Screen {
        background: #151617;
        color: #eeeeee;
    }
    #chat-root, #init-root {
        height: 100%;
    }
    #chat-root {
        padding: 1 2;
    }
    #transcript-view {
        height: 1fr;
    }
    #status-bar, #init-status {
        height: auto;
        color: #9ca3af;
        margin-top: 1;
    }
    #chat-composer, #commands {
        height: auto;
        margin-top: 1;
    }
    #input-row {
        height: 1;
    }
    #input-prefix {
        width: 3;
        color: #9ca3af;
    }
    Input {
        height: 1;
        min-height: 1;
        width: 1fr;
        border: none;
        background: #151617;
        padding: 0;
        margin: 0;
    }
    #approval-prompt {
        width: 100%;
        height: auto;
        padding: 1 2;
        margin-top: 1;
        border: round #374151;
        background: #111827;
    }
    """

    def __init__(self, config_path: str | Path | None = None, session_id: str | None = None):
        super().__init__()
        _configure_windows_console_utf8()
        self.config_path = config_path
        self.session_id = session_id
        self._startup_mode = session_id is None
        self.bundle: RuntimeBundle | None = None
        self.tui_state = TuiState()
        self.reducer = TuiStateReducer(self.tui_state)
        self.running = False
        self._task: asyncio.Task | None = None
        self._stream_refresh_scheduled = False
        self._stream_visible_chars = 0
        self._approval_provider: TuiApprovalProvider | None = None
        self._approval_waiter: asyncio.Future[ApprovalResponse] | None = None

    async def on_mount(self) -> None:
        """应用挂载后初始化运行时。"""
        self.set_interval(0.12, self._tick_transcript_animations)
        await self.load_or_initialize_runtime()

    async def on_unmount(self) -> None:
        """应用卸载时清理后台资源。"""
        if self._task and not self._task.done():
            self._task.cancel()
        if self.bundle is None:
            return
        bash_tool = self.bundle.services.tool_registry.get("bash")
        if bash_tool is not None and hasattr(bash_tool, "cleanup_all"):
            await bash_tool.cleanup_all()

    async def load_or_initialize_runtime(self) -> None:
        """加载 runtime；若本地尚未初始化则切换到初始化界面。"""
        if self.config_path is None:
            profile_config = get_profile_config_path()
            if not profile_config or not profile_config.exists():
                await self._show_init_screen("No Sprite profile found.")
                return

        try:
            self.bundle = build_runtime(config_path=self.config_path, session_id=self.session_id)
        except Exception as exc:
            if self.config_path is not None:
                raise
            await self._show_init_screen(f"No usable Sprite profile found: {exc}")
            return

        self._configure_runtime_bridges()
        self._sync_state_from_runtime(include_history=not self._startup_mode)
        await self._show_chat_screen()

    async def complete_initialization(
        self,
        *,
        home_dir: str | Path,
        preset_id: str,
        model: str,
        api_key: str,
    ) -> None:
        """完成初始化并切换到聊天界面。"""
        try:
            config_path = initialize_sprite_home(home_dir=home_dir, preset=preset_id, model=model, api_key=api_key)
            self.bundle = build_runtime(config_path=config_path)
        except Exception as exc:
            screen = self.screen
            if isinstance(screen, InitScreen):
                screen.query_one("#init-status").update_status("Initialization failed", str(exc))
            return

        self.tui_state = TuiState()
        self.reducer = TuiStateReducer(self.tui_state)
        self._startup_mode = False
        self._configure_runtime_bridges()
        self._sync_state_from_runtime()
        await self._show_chat_screen()

    def _configure_runtime_bridges(self) -> None:
        """为当前 runtime 注入 TUI 专属桥接能力。"""
        if self.bundle is None:
            return
        self._approval_provider = TuiApprovalProvider(self)
        agent = self.bundle.services.agent
        if hasattr(agent, "set_approval_provider"):
            agent.set_approval_provider(self._approval_provider)

    def _reset_session_approval_memory(self) -> None:
        """清空会话内审批记忆。"""
        if self._approval_provider is not None:
            self._approval_provider.clear_session_decisions()

    async def handle_chat_input(self, text: str) -> None:
        """处理聊天输入或斜杠命令。"""
        if self.bundle is None or self.running:
            return

        if text.startswith("/"):
            await self._handle_command(text)
            self.refresh_chat(force_scroll_end=True)
            return

        if self._startup_mode:
            await self._activate_fresh_session()

        self.reducer.add_user_message(text)
        self.bundle.services.agent.add_user_message(text)
        self.running = True
        self.refresh_chat(force_scroll_end=True)
        self._task = asyncio.create_task(self._run_agent())

    async def create_new_session(self) -> None:
        """创建新会话并刷新界面。"""
        if self.bundle is None or self.running:
            return
        self.bundle.services.agent.create_session()
        self._reset_session_approval_memory()
        self._startup_mode = False
        self._sync_state_from_runtime()
        self.reducer.add_command_result("/session new", "New session created.")
        self.refresh_chat(force_scroll_end=True)

    async def _activate_fresh_session(self) -> None:
        """从欢迎态切换到新会话。"""
        if self.bundle is None:
            return
        self.bundle.services.agent.create_session()
        self._reset_session_approval_memory()
        self._startup_mode = False
        self._sync_state_from_runtime()

    async def _run_agent(self) -> None:
        """运行 Agent 并将事件投递给 reducer。"""
        assert self.bundle is not None
        try:
            if self._should_use_streaming():
                await self.bundle.services.agent.run_streaming(
                    event_handler=self.handle_agent_event,
                    streaming_config=self.bundle.context.config.streaming,
                )
            else:
                await self.bundle.services.agent.run(event_handler=self.handle_agent_event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.reducer.apply_event(
                AgentEvent(type=AgentEventType.ERROR, content=str(exc), data={"stage": "tui"})
            )
        finally:
            self.running = False
            self.tui_state.running = False
            self._stream_visible_chars = 0
            self._sync_runtime_hints()
            self.refresh_chat(force_scroll_end=True)

    async def handle_agent_event(self, event: AgentEvent) -> None:
        """消费 Agent 事件并更新界面。"""
        self.reducer.apply_event(event)
        if event.type == AgentEventType.STREAMING_STARTED:
            self._stream_visible_chars = 0
            self._schedule_stream_refresh()
            return
        if event.type.name.startswith("STREAMING_") and event.type.name.endswith("DELTA"):
            self._schedule_stream_refresh()
            return
        if event.type in {AgentEventType.STREAMING_FINISHED, AgentEventType.DONE}:
            self._stream_visible_chars = 0
        self.refresh_chat(force_scroll_end=event.type.name in {"DONE", "TOOL_RESULT", "ASSISTANT_MESSAGE"})

    async def request_tool_approval(self, request: ApprovalRequest) -> ApprovalResponse:
        """在 TUI 中展示内嵌审批提示并等待用户选择。"""
        pending = build_pending_approval(request)
        if pending.tool_call_id:
            self.reducer.request_approval(
                tool_call_id=pending.tool_call_id,
                tool_name=pending.tool_name,
                reason=pending.reason,
                arguments=pending.arguments,
                invocation_id=pending.invocation_id,
            )
            self.refresh_chat(force_scroll_end=True)

        wait_future: asyncio.Future[ApprovalResponse] = asyncio.get_running_loop().create_future()
        self._approval_waiter = wait_future
        response = await wait_future
        self._approval_waiter = None

        if pending.tool_call_id:
            self.reducer.resolve_pending_approval(
                tool_call_id=pending.tool_call_id,
                approved=response.approved,
                remember_session=response.remember_session,
            )
            self.refresh_chat(force_scroll_end=True)
        return response

    def resolve_tool_approval(self, response: ApprovalResponse) -> None:
        """向当前审批等待者提交用户决策。"""
        if self._approval_waiter is None or self._approval_waiter.done():
            return
        self._approval_waiter.set_result(response)

    def refresh_chat(self, *, force_scroll_end: bool = False) -> None:
        """刷新聊天界面。"""
        self._sync_runtime_hints()
        self._advance_stream_animation()
        try:
            screen = self.screen
        except ScreenStackError:
            return
        if isinstance(screen, ChatScreen):
            screen.refresh_from_state(force_scroll_end=force_scroll_end)

    async def _handle_command(self, text: str) -> None:
        """执行应用层斜杠命令。"""
        assert self.bundle is not None
        result = await handle_app_command(text, self.bundle)
        if result.action == "exit":
            self.exit()
            return
        if result.action == "reload":
            await self._show_init_screen("Re-running Sprite initialization.")
            return

        command = text.strip()
        if command.startswith("/approvals"):
            self._reset_session_approval_memory()

        if command.startswith("/clear") or command.startswith("/session"):
            if command.startswith("/session switch") or command.startswith("/session new"):
                self._startup_mode = False
                self._reset_session_approval_memory()
            self._sync_state_from_runtime(include_history=not self._startup_mode)

        body = format_command_result(result)
        if body:
            self.reducer.add_command_result(text, body)

    def _sync_state_from_runtime(self, *, include_history: bool = True) -> None:
        """把 runtime 快照同步到 TUI 状态。"""
        if self.bundle is None:
            return

        history = self.bundle.services.agent.get_history() if include_history else []
        self.reducer.replace_history(history)
        self.reducer.load_sessions(
            self.bundle.services.agent.list_sessions(),
            None if self._startup_mode else self.bundle.services.agent.current_session_id(),
        )

        if self._startup_mode:
            self.tui_state.status_primary = ""
            self.tui_state.status_secondary = ""
        else:
            self.tui_state.status_primary = "Ready"
            self.tui_state.status_secondary = ""
        self._sync_runtime_hints()

    def _sync_runtime_hints(self) -> None:
        """刷新状态栏提示信息。"""
        if self.bundle is None:
            return
        self._sync_context_budget()
        self.tui_state.runtime_hints = (
            f"{self.tui_state.context_remaining_percent}% left"
            if self.tui_state.context_remaining_percent is not None
            else ""
        )

    def _resolve_context_window(self) -> int | None:
        """解析当前模型的上下文窗口。"""
        if self.bundle is None:
            return None
        context_window = getattr(self.bundle.context.config.llm, "context_window_tokens", None)
        if context_window is not None:
            return int(context_window)

        model = str(getattr(self.bundle.context.config.llm, "model", "") or "")
        if model.startswith("MiniMax-M2"):
            return MINIMAX_CONTEXT_WINDOW
        return None

    def _sync_context_budget(self) -> None:
        """同步上下文窗口剩余额度。"""
        if self.bundle is None:
            return
        context_window = self._resolve_context_window()
        self.tui_state.context_total_tokens = context_window
        if context_window is None:
            self.tui_state.context_used_tokens = None
            self.tui_state.context_remaining_tokens = None
            self.tui_state.context_remaining_percent = None
            return

        estimate_tokens = getattr(self.bundle.services.agent, "estimate_tokens", None)
        used_tokens = int(estimate_tokens()) if callable(estimate_tokens) else 0
        remaining = max(0, int(context_window) - used_tokens)
        self.tui_state.context_used_tokens = used_tokens
        self.tui_state.context_remaining_tokens = remaining
        self.tui_state.context_remaining_percent = max(0, min(100, round((remaining / context_window) * 100)))

    def _should_use_streaming(self) -> bool:
        """判断当前运行是否启用流式模式。"""
        if self.bundle is None:
            return False
        streaming = self.bundle.context.config.streaming
        return streaming.enabled and streaming.display_mode != "never"

    def _schedule_stream_refresh(self) -> None:
        """按节奏刷新流式输出。"""
        if self._stream_refresh_scheduled:
            return
        self._stream_refresh_scheduled = True
        self.set_timer(0.04, self._flush_stream_refresh)

    def _flush_stream_refresh(self) -> None:
        """执行一次流式刷新。"""
        self._stream_refresh_scheduled = False
        self.refresh_chat(force_scroll_end=True)
        if self.tui_state.active_stream is not None:
            self._schedule_stream_refresh()

    def _advance_stream_animation(self) -> None:
        """将流式正文按较平滑的节奏推进到界面。"""
        stream = self.tui_state.active_stream
        if stream is None:
            self._stream_visible_chars = 0
            return

        item = next(
            (candidate for candidate in self.tui_state.transcript_items if candidate.item_id == stream.item_id),
            None,
        )
        if item is None:
            self._stream_visible_chars = 0
            return

        full_text = item.source or stream.content or item.body
        backlog = max(0, len(full_text) - self._stream_visible_chars)
        step = max(4, min(18, backlog // 10 if backlog else 0))
        self._stream_visible_chars = min(len(full_text), self._stream_visible_chars + step)
        item.body = full_text[: self._stream_visible_chars]

    def _tick_transcript_animations(self) -> None:
        """推进 transcript 内的轻量动画。"""
        should_refresh = False
        for item in self.tui_state.transcript_items:
            if item.kind != TranscriptItemKind.CONTEXT_COMPACTED:
                continue
            if item.status != TranscriptItemStatus.RUNNING:
                continue
            phase = int(item.metadata.get("animation_phase", 0))
            direction = int(item.metadata.get("animation_direction", 1))
            label_length = max(1, len(item.title))
            phase += direction
            if phase >= label_length - 1:
                phase = label_length - 1
                direction = -1
            elif phase <= 0:
                phase = 0
                direction = 1
            item.metadata["animation_phase"] = phase
            item.metadata["animation_direction"] = direction
            should_refresh = True

        if should_refresh:
            self.refresh_chat(force_scroll_end=False)

    async def _show_chat_screen(self) -> None:
        """切换到聊天界面。"""
        if isinstance(self.screen, InitScreen):
            self.screen.dismiss()
        await self.push_screen(ChatScreen())

    async def _show_init_screen(self, reason: str) -> None:
        """切换到初始化界面。"""
        await self.push_screen(InitScreen(reason))


def main() -> None:
    """控制台脚本入口。"""
    _configure_windows_console_utf8()
    parser = create_argument_parser()
    args = parser.parse_args()
    app = SpriteTuiApp(config_path=args.config, session_id=args.session)
    app.run()


if __name__ == "__main__":
    main()
