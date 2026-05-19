"""审批交互协议定义。"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from agent.policy.decision import Decision
from agent.tools.metadata import ToolMetadata


class ApprovalState(str, Enum):
    """审批状态。"""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class ApprovalRequest(BaseModel):
    """审批请求。"""

    tool_call: dict[str, Any]
    metadata: ToolMetadata | None = None
    decision: Decision = Decision.ASK_USER
    justification: str | None = None
    timestamp: datetime = Field(default_factory=datetime.now)
    timeout_seconds: int = 60

    model_config = ConfigDict(arbitrary_types_allowed=True)

    def to_display_dict(self) -> dict[str, Any]:
        """转换为显示用字典。"""
        return {
            "tool_name": self.tool_call.get("name", "unknown"),
            "arguments": self.tool_call.get("arguments", {}),
            "decision": self.decision.value,
            "justification": self.justification,
            "timestamp": self.timestamp.isoformat(),
        }


class ApprovalResponse(BaseModel):
    """审批响应。"""

    approved: bool = Field(description="是否批准")
    remember_session: bool = Field(default=False, description="记住本次会话的决定")
    remember_permanent: bool = Field(default=False, description="永久记住此决定")
    reason: str | None = Field(default=None, description="拒绝原因")
    timestamp: datetime = Field(default_factory=datetime.now, description="响应时间")


class ApprovalProvider(Protocol):
    """审批提供者协议。"""

    async def request_approval(self, request: ApprovalRequest) -> ApprovalResponse:
        """请求用户审批。"""

    async def cancel_pending(self, tool_call_id: str) -> None:
        """取消待处理的审批。"""


class InMemoryApprovalStore:
    """内存审批状态存储。"""

    def __init__(self):
        self._approvals: dict[str, ApprovalRequest] = {}
        self._responses: dict[str, ApprovalResponse] = {}
        self._session_decisions: dict[str, Decision] = {}

    def add_pending(self, request_id: str, request: ApprovalRequest) -> None:
        """添加待处理审批请求。"""
        self._approvals[request_id] = request

    def get_pending(self, request_id: str) -> ApprovalRequest | None:
        """获取待处理审批请求。"""
        return self._approvals.get(request_id)

    def set_response(self, request_id: str, response: ApprovalResponse) -> None:
        """设置审批响应。"""
        self._responses[request_id] = response
        self._approvals.pop(request_id, None)

    def get_response(self, request_id: str) -> ApprovalResponse | None:
        """获取审批响应。"""
        return self._responses.get(request_id)

    def remember_session_decision(self, tool_name: str, decision: Decision) -> None:
        """记住本次会话的决定。"""
        self._session_decisions[tool_name] = decision

    def get_session_decision(self, tool_name: str) -> Decision | None:
        """获取会话级决定。"""
        return self._session_decisions.get(tool_name)

    def clear_session(self) -> None:
        """清除会话级决定。"""
        self._session_decisions.clear()

    def clear_all(self) -> None:
        """清除所有审批状态。"""
        self._approvals.clear()
        self._responses.clear()
        self._session_decisions.clear()
