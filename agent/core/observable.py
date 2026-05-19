"""可观测性数据模型。"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


def _generate_turn_id() -> str:
    """生成唯一 turn_id。"""
    return f"turn_{uuid.uuid4().hex[:12]}"


def _generate_run_id() -> str:
    """生成唯一 run_id。"""
    return f"run_{uuid.uuid4().hex[:12]}"


def _generate_step_id(turn_id: str, step_number: int) -> str:
    """生成唯一 step_id。"""
    return f"step_{turn_id.split('_', maxsplit=1)[1]}_{step_number:04d}"


def _generate_event_id() -> str:
    """生成唯一 event_id。"""
    return f"evt_{uuid.uuid4().hex[:12]}"


class ObservableEventType(str, Enum):
    """可观测事件类型。"""

    TURN_STARTED = "turn_started"
    TURN_COMPLETED = "turn_completed"
    TURN_FAILED = "turn_failed"
    STEP_STARTED = "step_started"
    STEP_COMPLETED = "step_completed"
    STEP_FAILED = "step_failed"
    LLM_REQUEST_STARTED = "llm_request_started"
    LLM_RESPONSE_RECEIVED = "llm_response_received"
    LLM_ERROR = "llm_error"
    TOOL_INVOCATION_STARTED = "tool_invocation_started"
    TOOL_INVOCATION_COMPLETED = "tool_invocation_completed"
    TOOL_INVOCATION_FAILED = "tool_invocation_failed"
    LOG_FILE_CREATED = "log_file_created"
    SESSION_RESUMED = "session_resumed"
    AGENT_STOPPED = "agent_stopped"


@dataclass
class ToolInvocation:
    """单次工具调用记录。"""

    invocation_id: str
    step_id: str | None = None
    tool_name: str = ""
    tool_source: str = "builtin"
    tool_category: str = "general"
    arguments: dict[str, Any] = field(default_factory=dict)
    arguments_sanitized: bool = False
    start_time: float = field(default_factory=time.time)
    end_time: float | None = None
    duration_ms: float | None = None
    success: bool | None = None
    error: str | None = None
    result_truncated: bool = False
    truncation_reason: str | None = None
    artifacts: list[str] = field(default_factory=list)
    result_preview: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "invocation_id": self.invocation_id,
            "step_id": self.step_id,
            "tool_name": self.tool_name,
            "tool_source": self.tool_source,
            "tool_category": self.tool_category,
            "arguments": self.arguments,
            "arguments_sanitized": self.arguments_sanitized,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_ms": self.duration_ms,
            "success": self.success,
            "error": self.error,
            "result_truncated": self.result_truncated,
            "truncation_reason": self.truncation_reason,
            "artifacts": self.artifacts,
            "result_preview": self.result_preview,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolInvocation:
        """从字典恢复对象。"""
        return cls(**data)


@dataclass
class Step:
    """单个执行步骤记录。"""

    step_id: str
    step_number: int
    turn_id: str
    start_time: float = field(default_factory=time.time)
    end_time: float | None = None
    tool_invocations: list[ToolInvocation] = field(default_factory=list)
    llm_request_id: str | None = None
    llm_response_id: str | None = None
    state: str = "running"
    error: str | None = None

    def add_invocation(self, invocation: ToolInvocation) -> None:
        """添加工具调用记录。"""
        self.tool_invocations.append(invocation)

    def complete(self, state: str = "completed", error: str | None = None) -> None:
        """标记步骤完成。"""
        self.end_time = time.time()
        self.state = state
        self.error = error

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "step_id": self.step_id,
            "step_number": self.step_number,
            "turn_id": self.turn_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "tool_invocations": [item.to_dict() for item in self.tool_invocations],
            "llm_request_id": self.llm_request_id,
            "llm_response_id": self.llm_response_id,
            "state": self.state,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Step:
        """从字典恢复对象。"""
        payload = data.copy()
        payload["tool_invocations"] = [
            ToolInvocation.from_dict(item) for item in payload.get("tool_invocations", [])
        ]
        return cls(**payload)


@dataclass
class Turn:
    """单次用户交互记录。"""

    turn_id: str
    user_input: str
    start_time: float = field(default_factory=time.time)
    end_time: float | None = None
    steps: list[Step] = field(default_factory=list)
    final_response: str | None = None
    stop_reason: str | None = None

    def create_new_step(self) -> Step:
        """创建新步骤。"""
        step_number = len(self.steps) + 1
        step = Step(
            step_id=_generate_step_id(self.turn_id, step_number),
            step_number=step_number,
            turn_id=self.turn_id,
        )
        self.steps.append(step)
        return step

    def complete(self, final_response: str | None = None, stop_reason: str | None = None) -> None:
        """标记轮次完成。"""
        self.end_time = time.time()
        self.final_response = final_response
        self.stop_reason = stop_reason

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "turn_id": self.turn_id,
            "user_input": self.user_input,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "steps": [step.to_dict() for step in self.steps],
            "final_response": self.final_response,
            "stop_reason": self.stop_reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Turn:
        """从字典恢复对象。"""
        payload = data.copy()
        payload["steps"] = [Step.from_dict(item) for item in payload.get("steps", [])]
        return cls(**payload)


@dataclass
class ObservableEvent:
    """可观测事件记录。"""

    event_type: str
    timestamp: float = field(default_factory=time.time)
    event_id: str = field(default_factory=_generate_event_id)
    source: str = "system"
    step_id: str | None = None
    invocation_id: str | None = None
    content: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    level: str = "info"

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "event_type": self.event_type,
            "source": self.source,
            "step_id": self.step_id,
            "invocation_id": self.invocation_id,
            "content": self.content,
            "metadata": self.metadata,
            "level": self.level,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ObservableEvent:
        """从字典恢复对象。"""
        payload = data.copy()
        if "metadata" not in payload and "data" in payload:
            payload["metadata"] = payload.pop("data")
        return cls(**payload)


class ObservableContext:
    """运行时可观测上下文。"""

    def __init__(self, run_id: str | None = None, start_time: float | None = None) -> None:
        self.run_id = run_id or _generate_run_id()
        self.start_time = start_time or time.time()
        self.turns: list[Turn] = []

    def create_new_turn(self, user_input: str) -> Turn:
        """创建新轮次。"""
        turn = Turn(turn_id=_generate_turn_id(), user_input=user_input)
        self.turns.append(turn)
        return turn

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "run_id": self.run_id,
            "start_time": self.start_time,
            "turns": [turn.to_dict() for turn in self.turns],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ObservableContext:
        """从字典恢复对象。"""
        if "run_id" not in data or "start_time" not in data:
            raise ValueError("ObservableContext 缺少必需字段")
        context = cls(run_id=data["run_id"], start_time=data["start_time"])
        context.turns = [Turn.from_dict(item) for item in data.get("turns", [])]
        return context
