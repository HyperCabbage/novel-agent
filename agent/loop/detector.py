"""循环检测器，防止无限重试和循环调用。"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel, Field

from agent.core.state import StopReason


class LoopDetector(BaseModel):
    """检测工具调用的循环模式。"""

    recent_calls: list[tuple[str, str]] = Field(default_factory=list)
    max_history: int = 10
    consecutive_failures: int = 0
    max_consecutive_failures: int = 3

    @staticmethod
    def _hash_args(args: dict[str, Any]) -> str:
        """计算参数摘要。"""
        normalized = json.dumps(args, sort_keys=True, default=str)
        return hashlib.md5(normalized.encode()).hexdigest()[:8]

    def is_loop(self, tool_name: str, args: dict[str, Any]) -> bool:
        """检测是否形成循环调用。"""
        args_hash = self._hash_args(args)
        return (tool_name, args_hash) in self.recent_calls

    def record_failure(self, tool_name: str, args: dict[str, Any]) -> bool:
        """记录一次失败调用。"""
        self.consecutive_failures += 1
        self.record(tool_name, args)
        return self.consecutive_failures >= self.max_consecutive_failures

    def record_success(self) -> None:
        """记录一次成功调用。"""
        self.consecutive_failures = 0

    def record(self, tool_name: str, args: dict[str, Any]) -> None:
        """记录一次工具调用。"""
        args_hash = self._hash_args(args)
        self.recent_calls.append((tool_name, args_hash))
        while len(self.recent_calls) > self.max_history:
            self.recent_calls.pop(0)

    def should_stop(self) -> tuple[bool, StopReason | None]:
        """判断是否应该停止执行。"""
        if self.consecutive_failures >= self.max_consecutive_failures:
            return True, StopReason.CONSECUTIVE_FAILURES
        return False, None

    def reset(self) -> None:
        """重置检测器状态。"""
        self.recent_calls = []
        self.consecutive_failures = 0
