"""规则定义和匹配结果。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from .decision import Decision

if TYPE_CHECKING:
    pass


@dataclass
class RuleMatch:
    """规则匹配结果。

    记录一次规则匹配的详细信息，包括匹配的规则和最终决策。
    """

    matched_prefix: list[str]  # 匹配的命令/路径前缀
    decision: Decision  # 决策结果
    justification: str | None = None  # 匹配规则的说明
    source: str = "config"  # 规则来源：config/mcp/skill/builtin


@dataclass
class Evaluation:
    """策略评估结果。

    包含最终的决策和所有匹配的规则列表。
    """

    decision: Decision  # 最终决策
    matched_rules: list[RuleMatch] = field(default_factory=list)  # 匹配的规则
    is_match: bool = True  # 是否有明确匹配（非启发式回退）
    justification: str | None = None  # 匹配的规则说明

    def is_allowed(self) -> bool:
        """判断是否允许执行。"""
        return self.decision.is_allowed()

    def is_denied(self) -> bool:
        """判断是否拒绝执行。"""
        return self.decision.is_denied()

    def needs_approval(self) -> bool:
        """判断是否需要用户审批。"""
        return self.decision.needs_approval()

    @classmethod
    def from_matched_rules(cls, rules: list[RuleMatch]) -> Evaluation:
        """从规则匹配列表创建评估结果。

        当有多个匹配规则时，取优先级最高的决策。

        Args:
            rules: 规则匹配列表

        Returns:
            评估结果
        """
        if not rules:
            raise ValueError("Rules list cannot be empty")

        # 按优先级排序，取最高优先级
        best_decision = max(rules, key=lambda r: r.decision.priority()).decision
        is_match = any(r.source != "heuristics" for r in rules)

        return cls(
            decision=best_decision,
            matched_rules=rules,
            is_match=is_match,
            justification=rules[0].justification if rules else None,
        )

    @classmethod
    def heuristics(cls, decision: Decision, command: list[str]) -> Evaluation:
        """创建启发式回退评估结果。

        当没有明确匹配规则时，使用启发式规则生成评估结果。

        Args:
            decision: 启发式决策
            command: 命令列表

        Returns:
            评估结果
        """
        return cls(
            decision=decision,
            matched_rules=[
                RuleMatch(
                    matched_prefix=command,
                    decision=decision,
                    justification="启发式规则回退",
                    source="heuristics",
                )
            ],
            is_match=False,
        )


class Rule(Protocol):
    """规则协议。

    定义规则必须实现的接口。
    """

    @property
    def name(self) -> str:
        """规则名称。"""
        ...

    @property
    def decision(self) -> Decision:
        """规则的决策。"""
        ...

    def matches(self, context: dict[str, Any]) -> RuleMatch | None:
        """检查上下文是否匹配此规则。

        Args:
            context: 规则匹配上下文，包含 tool_call、metadata 等

        Returns:
            匹配结果，如果规则不匹配返回 None
        """
        ...