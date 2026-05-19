"""策略配置模型定义。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .decision import Decision


class McpPolicyConfig(BaseModel):
    """MCP 工具策略配置。"""

    server: str = Field(description="MCP server 名称")
    default_decision: Decision = Field(
        default=Decision.ASK_USER,
        description="默认决策"
    )
    tool_patterns: list[str] = Field(
        default_factory=list,
        description="工具名匹配模式（支持通配符）"
    )
    require_justification: bool = Field(
        default=False,
        description="是否需要用户提供理由"
    )


class PolicyConfig(BaseModel):
    """策略引擎配置。"""

    enabled: bool = Field(default=True, description="是否启用策略引擎")

    # 工具组默认策略
    defaults: dict[str, Decision] = Field(
        default_factory=lambda: {
            "filesystem": Decision.ALLOW,
            "shell": Decision.ASK_USER,
            "mcp": Decision.ASK_USER,
            "memory": Decision.ALLOW,
            "skills": Decision.ALLOW,
            "git": Decision.ASK_USER,
            "web": Decision.ASK_USER,
            "unknown": Decision.ALLOW,
        },
        description="工具组默认策略"
    )

    # 危险命令检测
    dangerous_command_detection: bool = Field(
        default=True,
        description="是否启用危险命令检测"
    )
    dangerous_commands: list[list[str]] = Field(
        default_factory=list,
        description="额外的危险命令模式列表"
    )

    # MCP 配置
    mcp_servers: dict[str, McpPolicyConfig] = Field(
        default_factory=dict,
        description="MCP server 策略配置"
    )

    # 审批超时（秒）
    approval_timeout_seconds: int = Field(
        default=60,
        description="审批超时时间"
    )

    # 启发式规则回退
    heuristics_fallback: Decision = Field(
        default=Decision.ASK_USER,
        description="无匹配规则时的默认决策"
    )

    # Workspace 边界
    allow_outside_workspace: bool = Field(
        default=False,
        description="是否允许访问 workspace 外的文件"
    )

    model_config = {"use_enum_values": True}


class ToolResultConfig(BaseModel):
    """工具结果处理配置。"""

    max_tokens: int = Field(
        default=4096,
        description="最大 token 数"
    )
    truncate_with_summary: bool = Field(
        default=True,
        description="是否启用摘要"
    )
    summary_max_tokens: int = Field(
        default=512,
        description="摘要最大 token 数"
    )
    large_result_threshold: int = Field(
        default=10240,
        description="大结果阈值（字节）"
    )
    store_large_results: bool = Field(
        default=True,
        description="是否保存大结果到文件"
    )
    large_result_dir: str = Field(
        default=".tool-results",
        description="大结果保存目录"
    )