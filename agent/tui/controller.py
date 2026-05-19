"""TUI 控制器辅助函数。"""

from __future__ import annotations

from agent.tui.models import PlanStepViewModel


def build_plan_steps(entries: list[dict[str, str]]) -> list[PlanStepViewModel]:
    """把计划字典转换为视图模型。"""
    return [
        PlanStepViewModel(text=entry.get("text", ""), status=entry.get("status", "pending"))
        for entry in entries
        if entry.get("text")
    ]
