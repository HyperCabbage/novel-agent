"""Novel TUI 屏幕定义。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Input, Static

if TYPE_CHECKING:
    from .app import NovelTuiApp
    from .state import NovelTuiState


def _logo() -> Text:
    t = Text()
    t.append("  ╔══════════════════════════════════════════════╗\n", style="#818cf8 bold")
    t.append("  ║   Novel Agent - 小说创作助手                 ║\n", style="#818cf8 bold")
    t.append("  ╚══════════════════════════════════════════════╝", style="#818cf8 bold")
    return t


def _t(text: str, style: str = "") -> Text:
    return Text(text, style=style)


# ── HomeScreen ─────────────────────────────────────────────────────────────────

class HomeScreen(Screen[None]):
    BINDINGS = [
        Binding("up", "menu_up", show=False),
        Binding("down", "menu_down", show=False),
        Binding("enter", "menu_select", show=False),
        Binding("1", "select_0"),
        Binding("2", "select_1"),
        Binding("3", "select_2"),
        Binding("escape", "quit", show=False),
    ]

    def __init__(self):
        super().__init__()
        self._selection = 0
        self._menu_items = [
            ("创建新小说", "从零开始，创作一本新小说"),
            ("继续创作", "为已有小说继续写下一章"),
            ("修订章节", "修改已有小说已有章节"),
        ]

    def compose(self) -> ComposeResult:
        yield Static(_logo(), id="logo-area")
        yield Static("", id="menu-area")
        yield Static("↑↓ 选择  Enter 确认  1/2/3 直接操作  Q 退出", id="hint-area")

    def on_mount(self) -> None:
        self._refresh_menu()

    def action_menu_up(self) -> None:
        self._selection = (self._selection - 1) % len(self._menu_items)
        self._refresh_menu()

    def action_menu_down(self) -> None:
        self._selection = (self._selection + 1) % len(self._menu_items)
        self._refresh_menu()

    def _do_select(self, index: int) -> None:
        self._selection = index
        if index == 0:
            self.app.push_screen(CreateScreen())
        else:
            purpose = "continue" if index == 1 else "revise"
            self.app.push_screen(SelectWorkspaceScreen(purpose=purpose))

    def action_select_0(self) -> None:
        self._do_select(0)

    def action_select_1(self) -> None:
        self._do_select(1)

    def action_select_2(self) -> None:
        self._do_select(2)

    def action_menu_select(self) -> None:
        self._do_select(self._selection)

    def _refresh_menu(self) -> None:
        menu = self.query_one("#menu-area", Static)
        lines = ["", ""]
        for i, (label, desc) in enumerate(self._menu_items):
            marker = "▶" if i == self._selection else " "
            lines.append(f"    {marker}  [{i + 1}]  {label}")
            lines.append(f"           {desc}")
            lines.append("")
        menu.update("\n".join(lines))


# ── CreateScreen ───────────────────────────────────────────────────────────────

class CreateScreen(Screen[None]):
    BINDINGS = [
        Binding("escape", "go_back", "返回主菜单"),
    ]

    FIELD_LABELS = [
        "小说标题（必填）",
        "小说类型（可选，如：百合+TS+奇幻）",
        "故事构思（描述你想写什么样的故事）",
        "目标章节数（可选，填数字 = 一键创作全本；留空 = 只创建第1章）",
    ]

    FIELD_PLACEHOLDERS = [
        "例如：星之誓约",
        "例如：百合 + TS + 奇幻（直接回车使用默认）",
        "描述你的故事核心设定、主角、类型等",
        "例如：5（直接回车仅创建第1章）",
    ]

    def __init__(self):
        super().__init__()
        self._step = 0
        self._values: list[str] = ["", "", "", ""]

    def compose(self) -> ComposeResult:
        yield Static(_logo(), id="logo-area")
        yield Static(_t("创建新小说", "#818cf8 bold"), id="title-area")
        yield Static("", id="field-label")
        yield Input(placeholder=self.FIELD_PLACEHOLDERS[0], id="field-input")
        yield Static("Enter 继续   |   Esc 返回主菜单", id="hint-area")
        yield Static("", id="status-area")

    def on_mount(self) -> None:
        self._refresh()
        self.query_one("#field-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "field-input":
            return
        self._values[self._step] = event.input.value.strip()
        event.input.value = ""
        if self._step < 3:
            self._step += 1
            self._refresh()
            self.query_one("#field-input", Input).focus()
        else:
            self._submit()

    def action_go_back(self) -> None:
        self.app.pop_screen()

    def _refresh(self) -> None:
        self.query_one("#field-label", Static).update(self.FIELD_LABELS[self._step])
        self.query_one("#field-input", Input).placeholder = self.FIELD_PLACEHOLDERS[self._step]

    def _submit(self) -> None:
        title = self._values[0]
        if not title:
            self.query_one("#status-area", Static).update(_t("标题不能为空！", "#f87171"))
            return
        genre = self._values[1] or "百合 + TS + 奇幻"
        prompt = self._values[2] or "一个普通的奇幻故事"
        chapter_count = 0
        try:
            chapter_count = int(self._values[3]) if self._values[3].strip() else 0
        except ValueError:
            self.query_one("#status-area", Static).update(_t("章节数必须是数字！", "#f87171"))
            return
        app: NovelTuiApp = self.app  # type: ignore
        self.app.pop_screen()
        if chapter_count > 0:
            app.launch_create_all(title, genre, prompt, chapter_count)
        else:
            app.launch_create(title, genre, prompt)


# ── SelectWorkspaceScreen ─────────────────────────────────────────────────────

class SelectWorkspaceScreen(Screen[None]):
    BINDINGS = [
        Binding("up", "menu_up", show=False),
        Binding("down", "menu_down", show=False),
        Binding("enter", "menu_select", show=False),
        Binding("escape", "go_back", "返回"),
    ]

    def __init__(self, purpose: str = "continue"):
        super().__init__()
        self.purpose = purpose
        self._selection = 0
        self._workspaces: list[Path] = []

    def compose(self) -> ComposeResult:
        label = "继续创作" if self.purpose == "continue" else "修订章节"
        yield Static(_logo(), id="logo-area")
        yield Static(_t(f"{label} - 选择小说", "#818cf8 bold"), id="screen-title")
        yield Static("", id="ws-list")
        yield Static("↑↓ 选择  Enter 确认  Esc 返回", id="hint-area")

    def on_mount(self) -> None:
        self._load_workspaces()
        self._refresh()

    def action_go_back(self) -> None:
        self.app.pop_screen()

    def action_menu_up(self) -> None:
        if self._workspaces:
            self._selection = (self._selection - 1) % len(self._workspaces)
            self._refresh()

    def action_menu_down(self) -> None:
        if self._workspaces:
            self._selection = (self._selection + 1) % len(self._workspaces)
            self._refresh()

    def action_menu_select(self) -> None:
        if not self._workspaces:
            return
        ws = self._workspaces[self._selection]
        app: NovelTuiApp = self.app  # type: ignore
        self.app.pop_screen()
        if self.purpose == "continue":
            app.launch_continue(ws)
        else:
            app.launch_revise(ws, chapter=None)

    def _load_workspaces(self) -> None:
        base = Path("novels")
        if not base.exists():
            self._workspaces = []
            return
        self._workspaces = sorted(
            [p for p in base.iterdir() if p.is_dir() and (p / "novel_data").exists()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

    def _refresh(self) -> None:
        area = self.query_one("#ws-list", Static)
        if not self._workspaces:
            area.update("\n\n    未找到已创作的小说目录\n\n    请先创建新小说")
            return
        lines = ["", ""]
        for i, ws in enumerate(self._workspaces):
            marker = "▶" if i == self._selection else " "
            title = self._get_title(ws)
            key_hint = f"[{i + 1}]" if i < 9 else ""
            lines.append(f"    {marker}  {key_hint}  {title}  ({ws.name})")
        area.update("\n".join(lines))

    def _get_title(self, ws: Path) -> str:
        meta = ws / "novel_data" / "novel_meta.json"
        if not meta.exists():
            return "未知小说"
        import json
        try:
            return json.loads(meta.read_text(encoding="utf-8")).get("title", "未知小说")
        except Exception:
            return "未知小说"


# ── RunningScreen ─────────────────────────────────────────────────────────────

_SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


class RunningScreen(Screen[None]):
    BINDINGS = [
        Binding("escape", "go_home", "返回主菜单"),
    ]

    def __init__(self, title: str = "", subtitle: str = ""):
        super().__init__()
        self.running_title = title
        self.running_subtitle = subtitle
        self._state: "NovelTuiState | None" = None
        self._spinner_idx = 0
        self._start_time: float | None = None
        self._done: bool = False

    def compose(self) -> ComposeResult:
        yield Static(_logo(), id="logo-area")
        yield Static("", id="run-title")
        yield Static("", id="run-subtitle")
        yield Static("", id="progress-bar")
        yield Static("", id="log-area")
        yield Static("Esc 返回主菜单（任务在后台继续运行）", id="hint-area")

    def on_mount(self) -> None:
        self._start_time = time.time()
        self._refresh()
        self.set_interval(0.15, self._tick_spinner)

    def update_state(self, state: "NovelTuiState") -> None:
        self._state = state
        self._refresh()

    def mark_done(self) -> None:
        self._done = True
        self.query_one("#hint-area", Static).update(_t("按 Esc 或 Enter 返回主菜单", "#4ade80"))
        self._refresh()

    def _tick_spinner(self) -> None:
        if not self._done:
            self._spinner_idx = (self._spinner_idx + 1) % len(_SPINNER)
            self._refresh()

    def _refresh(self) -> None:
        self.query_one("#run-title", Static).update(_t(self.running_title, "#60a5fa bold"))
        self.query_one("#run-subtitle", Static).update(_t(self.running_subtitle, "#9ca3af"))

        # spinner + 阶段 + 耗时
        if self._done:
            icon = "✓"
            phase_text = self._state.phase if self._state else "完成"
            bar = f"  {icon}  {phase_text}"
            self.query_one("#progress-bar", Static).update(_t(bar, "#4ade80 bold"))
        else:
            spinner = _SPINNER[self._spinner_idx]
            phase_text = self._state.phase if self._state else ""
            elapsed_str = ""
            if self._start_time is not None:
                secs = int(time.time() - self._start_time)
                m, s = divmod(secs, 60)
                elapsed_str = f"已运行 {m} 分 {s} 秒"
            bar = f"  {spinner}  {phase_text}    {elapsed_str}" if phase_text else f"  {spinner}  {elapsed_str}"
            self.query_one("#progress-bar", Static).update(_t(bar, "#fbbf24"))

        log = self.query_one("#log-area", Static)
        if self._state and self._state.messages:
            lines = self._state.messages[-10:]
            log.update("\n".join(f"  {line}" for line in lines))
        else:
            log.update("  等待中...")
