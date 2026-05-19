"""日志文本格式化函数。"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol


class LogEntryLike(Protocol):
    """日志文本格式化所需的最小接口。"""

    timestamp: float
    category: str
    message: str
    step_id: str | None
    invocation_id: str | None

    @property
    def level(self) -> object:
        """日志级别对象。"""


def format_run_header(*, started_at: datetime, run_id: str) -> str:
    """格式化运行头部。"""
    return (
        "=" * 80
        + "\n"
        + f"Agent Run Log - {started_at.strftime('%Y-%m-%d %H:%M:%S')}\n"
        + f"Run ID: {run_id}\n"
        + "=" * 80
        + "\n\n"
    )


def format_entry_block(*, entry: LogEntryLike, index: int, metadata_json: str | None) -> str:
    """格式化单条日志文本块。"""
    lines = [
        "",
        "-" * 80,
        f"[{index}] {entry.level.value.upper()} - {entry.category}",
        f"Timestamp: {datetime.fromtimestamp(entry.timestamp).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}",
    ]
    if entry.step_id:
        lines.append(f"Step ID: {entry.step_id}")
    if entry.invocation_id:
        lines.append(f"Invocation ID: {entry.invocation_id}")
    lines.append("-" * 80)
    lines.append(entry.message)
    if metadata_json:
        lines.append(metadata_json)
    lines.append("")
    return "\n".join(lines)
