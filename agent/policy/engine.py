"""策略引擎核心实现。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from agent.tools.metadata import ToolCategory

from .config import PolicyConfig
from .dangerous import get_dangerous_reason, is_dangerous_command
from .decision import Decision
from .rules import Evaluation, RuleMatch

APPROVAL_MODE_DEFAULT = "default"
APPROVAL_MODE_ON_REQUEST = "on-request"
APPROVAL_MODE_NEVER = "never"
APPROVAL_MODES = {
    APPROVAL_MODE_DEFAULT,
    APPROVAL_MODE_ON_REQUEST,
    APPROVAL_MODE_NEVER,
}


class Policy:
    """工具调用策略引擎。"""

    def __init__(self, config: PolicyConfig | None = None, workspace_dir: str | Path | None = None):
        self._config = config or PolicyConfig()
        self._workspace_dir = Path(workspace_dir).expanduser().resolve() if workspace_dir is not None else None
        self._approval_mode_override: str | None = None

    @property
    def config(self) -> PolicyConfig:
        """返回当前策略配置。"""
        return self._config

    def set_approval_mode(self, mode: str | None) -> None:
        """设置会话级审批模式覆盖。"""
        if mode is None or mode == APPROVAL_MODE_DEFAULT:
            self._approval_mode_override = None
            return
        normalized = mode.strip().lower()
        if normalized not in APPROVAL_MODES:
            raise ValueError(f"Unsupported approval mode: {mode}")
        self._approval_mode_override = normalized

    def get_approval_mode(self) -> str:
        """返回当前会话级审批模式。"""
        return self._approval_mode_override or APPROVAL_MODE_DEFAULT

    def _to_decision(self, value: str | Decision) -> Decision:
        """将字符串或枚举转换为 Decision。"""
        if isinstance(value, str):
            return Decision.from_string(value)
        return value

    def _apply_approval_mode(self, decision: Decision) -> Decision:
        """根据会话级审批模式重写需审批决策。"""
        if decision != Decision.ASK_USER:
            return decision
        if self.get_approval_mode() == APPROVAL_MODE_NEVER:
            return Decision.ALLOW
        return Decision.ASK_USER

    def _to_rule_match(
        self,
        matched_prefix: list[str],
        decision: str | Decision,
        justification: str,
        source: str,
    ) -> RuleMatch:
        """构造规则命中结果。"""
        resolved = self._to_decision(decision)
        return RuleMatch(
            matched_prefix=matched_prefix,
            decision=resolved,
            justification=justification,
            source=source,
        )

    def check(
        self,
        tool_name: str,
        tool_category: ToolCategory | str,
        arguments: dict[str, Any] | None = None,
    ) -> Evaluation:
        """评估工具调用是否允许执行。"""
        if not self._config.enabled:
            return Evaluation(
                decision=Decision.ALLOW,
                matched_rules=[],
                is_match=True,
                justification="策略引擎已禁用",
            )

        category_str = tool_category.value if isinstance(tool_category, ToolCategory) else tool_category
        matched_rules: list[RuleMatch] = []

        default_decision = self._config.defaults.get(category_str, Decision.ASK_USER)
        actual_decision = self._apply_approval_mode(self._to_decision(default_decision))
        matched_rules.append(
            self._to_rule_match(
                matched_prefix=[tool_name],
                decision=actual_decision,
                justification=f"工具组 '{category_str}' 默认策略",
                source="config",
            )
        )

        command = None
        if arguments:
            command = self._extract_command(tool_name, arguments)
            if command:
                if self._config.dangerous_command_detection and is_dangerous_command(command):
                    reason = get_dangerous_reason(command) or "危险命令"
                    matched_rules.append(
                        self._to_rule_match(
                            matched_prefix=command,
                            decision=Decision.DENY,
                            justification=f"危险命令检测: {reason}",
                            source="builtin",
                        )
                    )

                for pattern in self._config.dangerous_commands:
                    if self._matches_pattern(command, pattern):
                        matched_rules.append(
                            self._to_rule_match(
                                matched_prefix=command,
                                decision=Decision.DENY,
                                justification=f"自定义危险命令: {' '.join(pattern)}",
                                source="config",
                            )
                        )

        if category_str == "mcp" and tool_name:
            server_name = self._extract_mcp_server(tool_name)
            if server_name and server_name in self._config.mcp_servers:
                mcp_config = self._config.mcp_servers[server_name]
                mcp_decision = self._apply_approval_mode(self._to_decision(mcp_config.default_decision))
                matched_rules.append(
                    self._to_rule_match(
                        matched_prefix=[tool_name],
                        decision=mcp_decision,
                        justification=f"MCP server '{server_name}' 策略",
                        source="config",
                    )
                )

        if category_str == "filesystem" and arguments and self._check_workspace_boundary(tool_name, arguments):
            matched_rules.append(
                self._to_rule_match(
                    matched_prefix=[tool_name],
                    decision=Decision.DENY,
                    justification="访问 workspace 外文件被拒绝",
                    source="builtin",
                )
            )

        if matched_rules:
            valid_rules = [rule for rule in matched_rules if hasattr(rule.decision, "priority")]
            best_decision = max(valid_rules, key=lambda rule: rule.decision.priority()).decision if valid_rules else matched_rules[0].decision
            is_match = any(rule.source != "heuristics" for rule in matched_rules)
            return Evaluation(
                decision=best_decision,
                matched_rules=matched_rules,
                is_match=is_match,
                justification=matched_rules[0].justification,
            )

        fallback = self._apply_approval_mode(self._to_decision(self._config.heuristics_fallback))
        return Evaluation.heuristics(decision=fallback, command=[tool_name])

    def _extract_command(self, tool_name: str, arguments: dict[str, Any] | None) -> list[str] | None:
        """从工具参数提取命令列表。"""
        del tool_name
        if not arguments:
            return None

        if "command" in arguments:
            command = arguments["command"]
            if isinstance(command, str):
                return command.split()
            if isinstance(command, list):
                return command

        if "cmd" in arguments:
            command = arguments["cmd"]
            if isinstance(command, str):
                return command.split()
            if isinstance(command, list):
                return command

        return None

    def _extract_mcp_server(self, tool_name: str) -> str | None:
        """从 MCP 工具名提取 server 名称。"""
        if not tool_name.startswith("mcp_"):
            return None
        parts = tool_name[4:].split("_", 1)
        return parts[0] if parts else None

    def _matches_pattern(self, command: list[str], pattern: list[str]) -> bool:
        """判断命令是否匹配危险模式。"""
        if len(command) < len(pattern):
            return False
        return all(command[index] == pattern[index] for index in range(len(pattern)))

    def get_default_decision(self, category: ToolCategory | str) -> Decision:
        """获取指定工具分类的默认决策。"""
        category_str = category.value if isinstance(category, ToolCategory) else category
        default = self._config.defaults.get(category_str, Decision.ASK_USER)
        return self._apply_approval_mode(self._to_decision(default))

    def update_config(self, config: PolicyConfig) -> None:
        """更新策略配置。"""
        self._config = config

    def _check_workspace_boundary(self, tool_name: str, arguments: dict[str, Any]) -> bool:
        """检查文件操作是否越过 workspace 边界。"""
        del tool_name
        if self._config.allow_outside_workspace:
            return False

        path = arguments.get("path") or arguments.get("file_path") or arguments.get("file")
        if not path:
            return False

        workspace = self._get_workspace_path()
        return not self._is_path_inside_workspace(str(path), workspace)

    def _get_workspace_path(self) -> Path | None:
        """返回 workspace 路径。"""
        if self._workspace_dir is not None:
            return self._workspace_dir
        workspace = os.environ.get("WORKSPACE") or os.environ.get("PWD")
        return Path(workspace).expanduser().resolve() if workspace else None

    def _is_path_inside_workspace(self, path: str, workspace: Path | None) -> bool:
        """判断路径是否位于 workspace 内。"""
        if workspace is None:
            return True

        requested = Path(path).expanduser()
        resolved = requested.resolve() if requested.is_absolute() else (workspace / requested).resolve()
        return resolved.is_relative_to(workspace)
