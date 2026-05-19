"""底层接口定义。

core 只定义智能体运行所需的最小接口，不绑定具体实现。
文件、Shell、Memory、Skills 等工具都通过这些接口暴露给智能体主循环。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from pydantic import BaseModel


class ToolResult(BaseModel):
    """工具执行结果的统一返回结构。"""

    success: bool
    content: str = ""
    error: str | None = None


if TYPE_CHECKING:
    # 仅在类型检查时导入，避免循环依赖
    from agent.tools.metadata import ToolMetadata as ToolMetadataType
else:
    ToolMetadataType = None


@runtime_checkable
class Tool(Protocol):
    """所有智能体工具的基础协议。"""

    @property
    def name(self) -> str:
        """工具名。"""
        raise NotImplementedError

    @property
    def description(self) -> str:
        """工具描述，会直接暴露给模型。"""
        raise NotImplementedError

    @property
    def parameters(self) -> dict[str, Any]:
        """工具参数结构描述。"""
        raise NotImplementedError

    async def execute(self, **kwargs: Any) -> ToolResult:
        """执行工具。"""
        raise NotImplementedError

    def to_schema(self) -> dict[str, Any]:
        """转换为 Anthropic 工具结构描述。"""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.parameters,
        }

    def to_openai_schema(self) -> dict[str, Any]:
        """转换为 OpenAI 函数工具结构描述。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    @property
    def metadata(self) -> ToolMetadataType | None:
        """工具运行时治理元数据，可选实现。

        返回 None 时，注册中心会使用默认推断逻辑。
        """
        return None
