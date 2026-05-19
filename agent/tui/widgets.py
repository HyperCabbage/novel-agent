"""TUI 兼容导出与命令结果格式化。"""

from __future__ import annotations

from agent.app.commands import CommandResult

from .composer import ChatComposer, CommandList, command_suggestions
from .session_sidebar import SessionSidebar
from .status_bar import RuntimeStatusBar
from .transcript import (
    TranscriptView,
    render_transcript_item,
    render_transcript_items,
    render_welcome_text,
)

SPRITE_LOGO_TEXT = "██  ██\n████████\n██ ██ ██\n████████"


def format_command_result(result: CommandResult) -> str:
    """把应用命令结果格式化为纯文本。"""
    if result.message:
        return result.message

    if result.title == "Help":
        return "\n".join(f"{item['command']}  {item['description']}" for item in result.data.get("commands", []))

    if result.title == "Config":
        config = result.data.get("config", {})
        return "\n".join(f"{key}: {value}" for key, value in config.items())

    if result.title == "Tools":
        tools = result.data.get("tools", [])
        return "\n\n".join(f"> {tool['name']}\n{tool['description']}" for tool in tools)

    if result.title == "Skills":
        skills = result.data.get("skills", [])
        if not skills:
            return "No skills found."
        return "\n".join(f"{skill['name']}  {skill['description']}" for skill in skills)

    if result.title == "History":
        return f"Messages: {result.data.get('messages', 0)}\nEstimated tokens: {result.data.get('estimated_tokens', 0)}"

    if result.title == "Session info":
        return "\n".join(f"{key}: {value}" for key, value in result.data.items())

    return result.title


__all__ = [
    "ChatComposer",
    "CommandList",
    "RuntimeStatusBar",
    "SessionSidebar",
    "SPRITE_LOGO_TEXT",
    "TranscriptView",
    "command_suggestions",
    "format_command_result",
    "render_transcript_item",
    "render_transcript_items",
    "render_welcome_text",
]
