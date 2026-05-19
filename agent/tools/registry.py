"""工具注册中心。

提供工具的注册、查询、去重、命名冲突检查等能力。
"""

from __future__ import annotations

from collections.abc import Iterator

from agent.core.interfaces import Tool

from .metadata import (
    RiskLevel,
    ToolCategory,
    ToolMetadata,
    ToolSource,
)


class DuplicateToolError(Exception):
    """尝试注册同名工具时抛出。"""

    pass


class ToolRegistry:
    """工具注册中心，提供工具的注册、查询、去重、命名冲突检查能力。"""

    def __init__(self):
        self._tools: dict[str, Tool] = {}
        self._metadata_cache: dict[str, ToolMetadata] = {}

    def register(self, tool: Tool) -> None:
        """注册工具，自动去重和命名冲突检查。"""
        name = tool.name
        if name in self._tools:
            raise DuplicateToolError(f"Tool with name '{name}' is already registered")
        self._tools[name] = tool
        self._metadata_cache.pop(name, None)  # 清除元数据缓存

    def register_many(self, tools: list[Tool]) -> None:
        """批量注册工具。"""
        for tool in tools:
            self.register(tool)

    def get(self, name: str) -> Tool | None:
        """按名称获取工具。"""
        return self._tools.get(name)

    def list_tools(self) -> list[Tool]:
        """列出所有已注册工具。"""
        return list(self._tools.values())

    def list_by_category(self, category: ToolCategory) -> list[Tool]:
        """按分组列出工具。"""
        result: list[Tool] = []
        for tool in self._tools.values():
            metadata = self._get_or_build_metadata(tool)
            if metadata.category == category:
                result.append(tool)
        return result

    def list_by_source(self, source: ToolSource) -> list[Tool]:
        """按来源列出工具。"""
        result: list[Tool] = []
        for tool in self._tools.values():
            metadata = self._get_or_build_metadata(tool)
            if metadata.source == source:
                result.append(tool)
        return result

    def get_metadata(self, name: str) -> ToolMetadata | None:
        """获取工具元数据。"""
        tool = self._tools.get(name)
        if tool is None:
            return None
        return self._get_or_build_metadata(tool)

    def get_all_metadata(self) -> list[ToolMetadata]:
        """获取所有工具元数据。"""
        return [self._get_or_build_metadata(tool) for tool in self._tools.values()]

    def has_tool(self, name: str) -> bool:
        """检查工具是否存在。"""
        return name in self._tools

    def _get_or_build_metadata(self, tool: Tool) -> ToolMetadata:
        """获取或构建工具元数据。"""
        name = tool.name
        if name in self._metadata_cache:
            return self._metadata_cache[name]

        # 优先使用工具自带的 metadata
        if hasattr(tool, "metadata") and tool.metadata is not None:
            metadata = tool.metadata
        else:
            metadata = build_builtin_metadata(tool)

        self._metadata_cache[name] = metadata
        return metadata

    def __iter__(self) -> Iterator[Tool]:
        """支持 for tool in registry。"""
        return iter(self._tools.values())

    def __len__(self) -> int:
        """工具总数。"""
        return len(self._tools)


def build_builtin_metadata(tool: Tool) -> ToolMetadata:
    """为内置工具构建默认元数据。

    根据工具名称推断其分类和风险等级。
    """
    name = tool.name
    parameters = tool.parameters

    # 根据工具名推断分类
    if name in ("read_file", "write_file", "edit_file"):
        category = ToolCategory.FILESYSTEM
        if name == "read_file":
            risk_level = RiskLevel.READONLY
        else:
            risk_level = RiskLevel.WORKSPACE_WRITE
    elif name in ("bash", "bash_output", "bash_kill"):
        category = ToolCategory.SHELL
        risk_level = RiskLevel.SHELL if name == "bash" else RiskLevel.READONLY
    elif name in ("record_memory", "recall_memory"):
        category = ToolCategory.MEMORY
        if name == "record_memory":
            risk_level = RiskLevel.WORKSPACE_WRITE
        else:
            risk_level = RiskLevel.READONLY
    elif name == "get_skill":
        category = ToolCategory.SKILLS
        risk_level = RiskLevel.READONLY
    else:
        category = ToolCategory.FILESYSTEM
        risk_level = RiskLevel.READONLY

    # shell 类工具默认需要审批
    requires_approval = risk_level == RiskLevel.SHELL

    return ToolMetadata(
        name=name,
        description=tool.description,
        parameters=parameters,
        source=ToolSource.BUILTIN,
        category=category,
        risk_level=risk_level,
        requires_approval=requires_approval,
    )
