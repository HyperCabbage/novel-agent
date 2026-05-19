"""策略决策类型定义。"""

from enum import Enum


class Decision(str, Enum):
    """策略决策结果。

    策略引擎对工具调用的最终判断。
    """

    ALLOW = "allow"  # 直接执行
    DENY = "deny"  # 直接拒绝
    ASK_USER = "ask_user"  # 需要用户确认

    @classmethod
    def from_string(cls, value: str) -> "Decision":
        """从字符串解析决策类型。

        Args:
            value: 字符串值，可以是 "allow"、"deny"、"ask_user"

        Returns:
            对应的 Decision 枚举值

        Raises:
            ValueError: 当值无效时
        """
        mapping = {
            "allow": cls.ALLOW,
            "deny": cls.DENY,
            "ask_user": cls.ASK_USER,
            "ask": cls.ASK_USER,
            "prompt": cls.ASK_USER,
        }
        normalized = value.lower().strip()
        if normalized not in mapping:
            raise ValueError(f"Invalid decision value: {value}")
        return mapping[normalized]

    def is_allowed(self) -> bool:
        """判断是否允许执行。"""
        return self == self.ALLOW

    def is_denied(self) -> bool:
        """判断是否拒绝执行。"""
        return self == self.DENY

    def needs_approval(self) -> bool:
        """判断是否需要用户审批。"""
        return self == self.ASK_USER

    def priority(self) -> int:
        """返回决策优先级，用于多规则合并时确定最终决策。

        优先级顺序：DENY > ASK_USER > ALLOW
        """
        return {
            Decision.DENY: 3,
            Decision.ASK_USER: 2,
            Decision.ALLOW: 1,
        }[self]