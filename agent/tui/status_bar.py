"""运行时状态栏组件。"""

from __future__ import annotations

from rich.text import Text
from textual.widgets import Static

IDLE_PRIMARY_VALUES = {"", "Ready", "Error", "Cancelled", "Stopped"}


class RuntimeStatusBar(Static):
    """底部状态栏。"""

    current_text = ""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._primary = ""
        self._secondary = ""
        self._hint = ""
        self._phase = 0
        self._direction = 1

    def on_mount(self) -> None:
        """挂载后启动轻量动画时钟。"""
        self.set_interval(0.09, self._tick_primary_animation)

    def update_status(self, primary: str, secondary: str = "", hint: str = "") -> None:
        """刷新状态栏内容。"""
        self._primary = primary
        self._secondary = secondary
        self._hint = hint
        segments = [segment for segment in (primary, secondary, hint) if segment]
        self.current_text = " | ".join(segments)
        self._render_status()

    def _tick_primary_animation(self) -> None:
        """在工作状态下推进扫光动画。"""
        if self._primary in IDLE_PRIMARY_VALUES:
            if self._phase != 0 or self._direction != 1:
                self._phase = 0
                self._direction = 1
            return

        self._phase += self._direction
        if self._phase >= len(self._primary) - 1:
            self._phase = max(0, len(self._primary) - 1)
            self._direction = -1
        elif self._phase <= 0:
            self._phase = 0
            self._direction = 1
        self._render_status()

    def _render_status(self) -> None:
        """根据当前状态字段重绘状态栏。"""
        output = Text()
        if self._primary:
            style = "#6b7280 bold" if self._primary not in IDLE_PRIMARY_VALUES else "bold"
            output.append(self._primary, style=style)
            if self._primary not in IDLE_PRIMARY_VALUES:
                start = self._phase
                end = min(len(self._primary), start + 3)
                output.stylize("#f3f4f6 bold", start, end)
        if self._secondary:
            if output.plain:
                output.append(" | ", style="#6b7280")
            output.append(self._secondary, style="#9ca3af")
        if self._hint:
            if output.plain:
                output.append(" | ", style="#6b7280")
            output.append(self._hint, style="#6b7280")
        self.update(output)
