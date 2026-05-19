"""Transcript 渲染与滚动视图。"""

from __future__ import annotations

from rich.console import Group
from rich.markdown import Markdown
from rich.padding import Padding
from rich.rule import Rule
from rich.text import Text
from textual.containers import VerticalScroll
from textual.widgets import Static

from agent.tui.models import ToolCallState, TranscriptItem, TranscriptItemKind

TITLE_STYLE = "#e5e7eb bold"
USER_STYLE = "#7dd3fc bold"
ASSISTANT_STYLE = "#e5e7eb bold"
TOOL_RUNNING_STYLE = "#d1d5db bold"
TOOL_SUCCESS_STYLE = "#d1d5db bold"
TOOL_ERROR_STYLE = "#fca5a5 bold"
TOOL_BLOCKED_STYLE = "#fbbf24 bold"
MUTED_STYLE = "#9ca3af"
ERROR_STYLE = "#f87171"
WELCOME_ICON_STYLE = "#60a5fa bold"
WELCOME_ICON_INIT_STYLE = "#d1d5db bold"
TOOL_REQUEST_STYLE = "#f3f4f6"
TOOL_DETAIL_STYLE = "#9ca3af"


def _block(title: str, body: object, *, title_style: str = TITLE_STYLE) -> Group:
    """构造统一的 transcript 消息块。"""
    return Group(Text(title, style=title_style), Padding(body, (0, 2, 0, 2)))


def _tool_state_label(tool_name: str, state: ToolCallState) -> tuple[str, str]:
    """返回工具状态标题与颜色。"""
    if state == ToolCallState.RUNNING:
        return f"• Running {tool_name}", TOOL_RUNNING_STYLE
    if state == ToolCallState.SUCCESS:
        return f"• Ran {tool_name}", TOOL_SUCCESS_STYLE
    if state == ToolCallState.APPROVAL_REQUIRED:
        return f"• Approval needed for {tool_name}", TOOL_BLOCKED_STYLE
    return f"• {tool_name} failed", TOOL_ERROR_STYLE


def _tool_body(item: TranscriptItem) -> Text:
    """渲染工具调用主体。"""
    tool = item.tool
    if tool is None:
        return Text("")

    lines = Text()
    if tool.request_line:
        lines.append("└ ", style=TOOL_DETAIL_STYLE)
        lines.append(tool.request_line, style=TOOL_REQUEST_STYLE)

    for detail in tool.detail_lines:
        if lines.plain:
            lines.append("\n")
        lines.append("└ ", style=TOOL_DETAIL_STYLE)
        style = TOOL_ERROR_STYLE if tool.state == ToolCallState.ERROR else TOOL_DETAIL_STYLE
        lines.append(detail, style=style)

    if tool.duration_ms is not None and tool.state != ToolCallState.RUNNING:
        if lines.plain:
            lines.append("\n")
        lines.append("└ ", style=TOOL_DETAIL_STYLE)
        lines.append(f"{tool.duration_ms} ms", style=TOOL_DETAIL_STYLE)

    return lines


def _context_compacted_rule(item: TranscriptItem) -> Rule:
    """渲染上下文压缩分隔线。"""
    label = Text(item.title, style=MUTED_STYLE)
    if item.status.value == "running":
        phase = int(item.metadata.get("animation_phase", 0))
        start = max(0, min(phase, len(label.plain)))
        end = min(len(label.plain), start + 4)
        if start < end:
            label.stylize("#f3f4f6 bold", start, end)
    return Rule(label, style="#6b7280")


def render_welcome_text(body: str) -> Text:
    """渲染欢迎页文本。"""
    output = Text()
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if index:
            output.append("\n")
        if line.startswith("rabbit:"):
            _, tone, content = line.split(":", maxsplit=2)
            output.append(content, style=WELCOME_ICON_INIT_STYLE if tone == "mono" else WELCOME_ICON_STYLE)
        elif line == "Sprite":
            output.append(line, style=TITLE_STYLE)
        elif (
            line.startswith("Provider")
            or line.startswith("Model")
            or line.startswith("Workspace")
            or line.startswith("Session")
            or line.startswith("Home")
            or line == "Loading runtime..."
        ):
            output.append(line, style=MUTED_STYLE)
        else:
            output.append(line)
    return output


def render_transcript_items(items: list[TranscriptItem]) -> Group:
    """将转录项列表渲染为 Rich 组。"""
    renderables: list[object] = []
    for item in items:
        renderable = render_transcript_item(item)
        if renderable is None:
            continue
        if renderables:
            renderables.append(Text(""))
        renderables.append(renderable)
    return Group(*renderables)


def render_transcript_item(item: TranscriptItem) -> object | None:
    """渲染单个转录项。"""
    if item.kind == TranscriptItemKind.USER_MESSAGE:
        return _block("You", Text(item.body), title_style=USER_STYLE)

    if item.kind == TranscriptItemKind.ASSISTANT_STREAM:
        return _block("Sprite", Text(item.body), title_style=ASSISTANT_STYLE)

    if item.kind == TranscriptItemKind.ASSISTANT_FINAL:
        return _block("Sprite", Markdown(item.source or item.body), title_style=ASSISTANT_STYLE)

    if item.kind == TranscriptItemKind.TOOL_CALL and item.tool is not None:
        title, style = _tool_state_label(item.tool.tool_name, item.tool.state)
        return _block(title, _tool_body(item), title_style=style)

    if item.kind in {TranscriptItemKind.PLAN_PROPOSED, TranscriptItemKind.PLAN_UPDATE}:
        header = "Updated Plan" if item.kind == TranscriptItemKind.PLAN_UPDATE else "Proposed Plan"
        lines = []
        for step in item.plan:
            marker = "x" if step.status == "completed" else "-"
            if step.status == "in_progress":
                marker = "*"
            lines.append(f"[{marker}] {step.text}")
        return _block(header, Text("\n".join(lines)))

    if item.kind == TranscriptItemKind.CONTEXT_COMPACTED:
        return _context_compacted_rule(item)

    if item.kind == TranscriptItemKind.ERROR:
        return _block("Error", Text(item.body, style=ERROR_STYLE), title_style=ERROR_STYLE)

    if item.kind == TranscriptItemKind.COMMAND_RESULT:
        body = Text(item.body, style=MUTED_STYLE) if item.body else Text("")
        return _block(item.title, body, title_style=MUTED_STYLE)

    if item.kind in {
        TranscriptItemKind.SEPARATOR,
        TranscriptItemKind.REASONING_SUMMARY,
        TranscriptItemKind.STATUS_NOTE,
    }:
        return None

    return Text(item.body or item.title)


class TranscriptContent(Static):
    """转录内容承载组件。"""


class TranscriptView(VerticalScroll):
    """可滚动的 transcript 视图。"""

    can_focus = True

    def compose(self):
        """创建内部内容组件。"""
        yield TranscriptContent(id="transcript-content")

    def update_items(
        self,
        items: list[TranscriptItem],
        *,
        welcome_text: str | None = None,
        force_scroll_end: bool = False,
    ) -> None:
        """刷新转录内容。"""
        content = self.query_one("#transcript-content", TranscriptContent)
        should_scroll_end = force_scroll_end or self.is_vertical_scroll_end or self.max_scroll_y == 0
        if items:
            content.update(render_transcript_items(items))
        else:
            content.update(render_welcome_text(welcome_text or ""))
        if should_scroll_end:
            self.call_after_refresh(self.scroll_end, animate=False)
