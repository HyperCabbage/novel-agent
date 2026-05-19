"""工具元数据定义。

定义工具来源、分组、风险等级等治理元数据，以及运行时元数据容器。
"""

from enum import Enum
from typing import Any

from pydantic import BaseModel


class ToolSource(str, Enum):
    """工具注册时的来源标识。"""

    BUILTIN = "builtin"  # 内置工具（read_file/write_file/bash 等）
    MCP = "mcp"  # MCP 服务器提供的工具
    SKILL = "skill"  # Skill 加载的工具
    PLUGIN = "plugin"  # 插件系统加载的工具


class ToolCategory(str, Enum):
    """工具功能分组。"""

    FILESYSTEM = "filesystem"  # 文件操作工具
    SHELL = "shell"  # 命令执行工具
    MEMORY = "memory"  # 记忆读写工具
    SKILLS = "skills"  # 技能加载工具
    MCP = "mcp"  # MCP 工具
    GIT = "git"  # Git 操作工具
    WEB = "web"  # Web 相关工具
    NOVEL_CHAPTER = "novel_chapter"  # 章节管理
    NOVEL_CHARACTER = "novel_character"  # 人物管理
    NOVEL_OUTLINE = "novel_outline"  # 大纲管理
    NOVEL_WORLD = "novel_world"  # 世界观设定
    NOVEL_MEMORY = "novel_memory"  # 情节记忆
    NOVEL_QUALITY = "novel_quality"  # 质量评分与记忆


class RiskLevel(str, Enum):
    """工具执行风险等级。"""

    READONLY = "readonly"  # 只读，无副作用
    WORKSPACE_WRITE = "workspace-write"  # 写入工作空间内文件
    SHELL = "shell"  # 执行 Shell 命令
    NETWORK = "network"  # 网络访问
    EXTERNAL = "external"  # 外部系统交互


class ToolMetadata(BaseModel):
    """工具的运行时治理元数据。"""

    name: str  # 工具唯一名称
    description: str  # 工具描述
    parameters: dict[str, Any]  # 参数 schema
    source: ToolSource  # 工具来源
    category: ToolCategory  # 工具分组
    risk_level: RiskLevel  # 风险等级
    requires_approval: bool = False  # 是否需要用户审批
    timeout_seconds: int = 120  # 默认超时时间
    allowed_in_sandbox: bool = True  # 是否允许在沙箱中运行
    display_name: str | None = None  # 显示名称
    parallel_safe: bool = True  # 是否可并行执行
