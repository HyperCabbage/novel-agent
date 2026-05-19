"""步骤执行上下文定义。"""

from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter
from typing import TYPE_CHECKING

from agent.core.state import AgentState, StopReason
from agent.core.types import AgentEvent

if TYPE_CHECKING:
    from agent.core.interfaces import ToolResult
    from agent.core.observable import ToolInvocation


@dataclass
class StepContext:
    """单个步骤的执行上下文。"""

    step_number: int
    start_time: float = field(default_factory=perf_counter)
    turn_id: str | None = None
    step_id: str | None = None
    state: AgentState = AgentState.PREPARING
    tool_call_results: dict[str, ToolResult] = field(default_factory=dict)
    invocations: list[ToolInvocation] = field(default_factory=list)
    events: list[AgentEvent] = field(default_factory=list)
    error: str | None = None
    stop_reason: StopReason | None = None

    def duration_ms(self) -> float:
        """返回当前步骤已消耗的毫秒数。"""
        return (perf_counter() - self.start_time) * 1000

    def add_event(self, event: AgentEvent) -> None:
        """记录步骤事件。"""
        self.events.append(event)

    def set_state(self, new_state: AgentState) -> None:
        """更新步骤状态。"""
        self.state = new_state
