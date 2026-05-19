"""Policy Engine 模块。

提供工具调用的策略判断能力，包括规则匹配、危险命令检测和用户审批。
"""

from agent.policy.approvals import (
    ApprovalProvider,
    ApprovalRequest,
    ApprovalResponse,
    ApprovalState,
)
from agent.policy.config import McpPolicyConfig, PolicyConfig
from agent.policy.dangerous import (
    contains_system_path,
    get_command_risk_level,
    get_dangerous_reason,
    is_dangerous_command,
)
from agent.policy.decision import Decision
from agent.policy.engine import Policy
from agent.policy.rules import Evaluation, Rule, RuleMatch

__all__ = [
    "Decision",
    "Rule",
    "RuleMatch",
    "Evaluation",
    "Policy",
    "PolicyConfig",
    "McpPolicyConfig",
    "is_dangerous_command",
    "contains_system_path",
    "get_dangerous_reason",
    "get_command_risk_level",
    "ApprovalRequest",
    "ApprovalResponse",
    "ApprovalProvider",
    "ApprovalState",
]
