"""小说创作 TUI 应用 — 导航与状态管理。

异步工作协程委托给 workers.py，保持本文件精简。
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from textual.app import App, ScreenStackError
from textual.binding import Binding

from .screens import HomeScreen, RunningScreen
from .state import NovelTuiState
from .workers import do_create, do_continue, do_revise, do_create_all

CONFIG_ENV_VAR = "NOVEL_CONFIG"
DEFAULT_CONFIG = "novel_config.yaml"


def _configure_windows_console_utf8() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleCP(65001)
        kernel32.SetConsoleOutputCP(65001)
    except Exception:
        pass
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            continue


class NovelTuiApp(App):
    TITLE = "Novel Agent"
    SUB_TITLE = "小说创作助手"
    CSS = """
    Screen {
        background: #0f1117;
        color: #e5e7eb;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "退出"),
    ]

    def __init__(self, config_path: str | None = None):
        super().__init__()
        _configure_windows_console_utf8()
        self.config_path = config_path or os.environ.get(CONFIG_ENV_VAR) or DEFAULT_CONFIG
        self.config = None
        self.workspace_dir: Path | None = None
        self._running_task: asyncio.Task | None = None
        self._state: NovelTuiState = NovelTuiState()

    # ── 导航 ──────────────────────────────────────────────────────────────────

    def on_mount(self) -> None:
        self.push_screen(HomeScreen())

    def action_quit(self) -> None:
        self._dismiss_running()
        self.exit()

    def action_go_home(self) -> None:
        self._dismiss_running()
        while len(self.screen_stack) > 1:
            self.pop_screen()
        self.push_screen(HomeScreen())

    def _dismiss_running(self) -> None:
        if self._running_task and not self._running_task.done():
            self._running_task.cancel()

    # ── 状态推送 ──────────────────────────────────────────────────────────────

    def _set_state(self, msg: str) -> None:
        self._state.update(msg)
        self._refresh_running()

    def _set_phase(self, phase: str) -> None:
        self._state.phase = phase
        self._refresh_running()

    def _task_done(self) -> None:
        try:
            screen = self.screen
            if isinstance(screen, RunningScreen):
                screen.mark_done()
        except ScreenStackError:
            pass
        self.call_later(self.action_go_home)

    def _refresh_running(self) -> None:
        try:
            screen = self.screen
            if isinstance(screen, RunningScreen):
                screen.update_state(self._state)
        except ScreenStackError:
            pass

    # ── 启动入口（由 screens 调用，在 UI 线程同步执行） ─────────────────────────

    def launch_create(self, title: str, genre: str, prompt: str) -> None:
        self.push_screen(RunningScreen(title=f"正在创作《{title}》...", subtitle="初始化中..."))
        self._running_task = asyncio.create_task(do_create(self, title, genre, prompt))

    def launch_continue(self, workspace: Path) -> None:
        self.workspace_dir = workspace
        self.push_screen(RunningScreen(title="收集上下文中...", subtitle="请稍候"))
        self._running_task = asyncio.create_task(do_continue(self, workspace))

    def launch_create_all(self, title: str, genre: str, prompt: str, chapter_count: int) -> None:
        self.push_screen(RunningScreen(title=f"一键创作《{title}》(共{chapter_count}章)...", subtitle="初始化中..."))
        self._running_task = asyncio.create_task(do_create_all(self, title, genre, prompt, chapter_count))

    def launch_revise(self, workspace: Path, chapter: int | None) -> None:
        self.workspace_dir = workspace
        self.push_screen(RunningScreen(title=f"正在修订第{chapter}章...", subtitle="修订中"))
        self._running_task = asyncio.create_task(do_revise(self, workspace, chapter))


def main() -> None:
    _configure_windows_console_utf8()
    app = NovelTuiApp()
    app.run()