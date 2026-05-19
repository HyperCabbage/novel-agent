"""工具组装辅助函数。"""

from pathlib import Path

from agent.config.defaults import DEFAULT_MEMORY_FILENAME, DEFAULT_READ_MAX_TOKENS
from agent.config.models import GroupedToolsConfig

from .bash import BashKillTool, BashOutputTool, BashTool
from .file import EditTool, ReadTool, WriteTool
from .memory import RecallMemoryTool, RecordMemoryTool
from .registry import ToolRegistry
from .skills import create_skill_tools


def create_tool_registry(
    config: GroupedToolsConfig,
    workspace_dir: str,
    memory_file: str | Path | None = None,
    skills_dir: str | None = None,
) -> ToolRegistry:
    """根据分组配置和工作空间路径创建工具注册中心。

    Args:
        config: 分组工具配置
        workspace_dir: 工作空间目录
        memory_file: 记忆文件路径
        skills_dir: 技能目录路径

    Returns:
        包含已注册工具的 ToolRegistry 实例
    """
    registry = ToolRegistry()
    resolved_memory_file = Path(memory_file) if memory_file else Path(workspace_dir) / DEFAULT_MEMORY_FILENAME
    resolved_skills_dir = skills_dir or workspace_dir  # 默认使用 workspace

    # 文件系统工具组
    if config.filesystem.enabled:
        fs_group_config = config.filesystem
        registry.register_many([
            ReadTool(
                workspace_dir=workspace_dir,
                allow_outside_workspace=fs_group_config.allow_outside_workspace,
                max_tokens=DEFAULT_READ_MAX_TOKENS,
            ),
            WriteTool(
                workspace_dir=workspace_dir,
                allow_outside_workspace=fs_group_config.allow_outside_workspace,
            ),
            EditTool(
                workspace_dir=workspace_dir,
                allow_outside_workspace=fs_group_config.allow_outside_workspace,
            ),
        ])

    # Shell 工具组
    if config.shell.enabled:
        bash_tool = BashTool(workspace_dir=workspace_dir)
        registry.register(bash_tool)
        registry.register(BashOutputTool(bash_tool.state))
        registry.register(BashKillTool(bash_tool.state))

    # 记忆工具组
    if config.memory.enabled:
        registry.register(RecordMemoryTool(memory_file=str(resolved_memory_file)))
        registry.register(RecallMemoryTool(memory_file=str(resolved_memory_file)))

    # 技能工具组
    if config.skills.enabled:
        skill_tools, _ = create_skill_tools(resolved_skills_dir, include_bundled=True)
        registry.register_many(skill_tools)

    return registry
