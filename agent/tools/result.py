"""结构化工具结果定义。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from agent.tools.metadata import RiskLevel, ToolCategory, ToolSource


class ToolResultMetadata(BaseModel):
    """工具结果的元数据。

    包含工具执行的详细信息，用于可观测性和调试。
    """

    duration_ms: int = Field(default=0, description="执行耗时（毫秒）")
    file_paths: list[str] = Field(default_factory=list, description="操作的文件路径")
    exit_code: int | None = Field(default=None, description="退出码")
    stdout: str | None = Field(default=None, description="标准输出")
    stderr: str | None = Field(default=None, description="标准错误")
    tool_source: ToolSource | None = Field(default=None, description="工具来源")
    tool_category: ToolCategory | None = Field(default=None, description="工具类别")
    risk_level: RiskLevel | None = Field(default=None, description="风险等级")
    truncated_reason: str | None = Field(default=None, description="截断原因")


class StructuredToolResult(BaseModel):
    """工具执行的结构化结果。

    扩展了原有的 ToolResult，包含丰富的元数据和产物信息。
    """

    success: bool = Field(description="执行是否成功")
    content: str = Field(default="", description="主要内容")
    error: str | None = Field(default=None, description="错误信息")

    # 扩展元数据
    metadata: ToolResultMetadata = Field(
        default_factory=ToolResultMetadata,
        description="执行元数据"
    )

    # 产物
    artifacts: list[str] = Field(default_factory=list, description="生成的文件路径")

    # 截断信息
    is_truncated: bool = Field(default=False, description="是否被截断")
    truncated_reason: str | None = Field(default=None, description="截断原因")

    # UI 展示
    display: str | None = Field(default=None, description="展示摘要")
    model_content: str | None = Field(default=None, description="给模型的内容")

    def to_tool_result(self) -> dict[str, Any]:
        """转换为兼容旧版 ToolResult 的字典。

        Returns:
            兼容的字典格式
        """
        return {
            "success": self.success,
            "content": self.model_content or self.content,
            "error": self.error,
        }

    @classmethod
    def from_tool_result(
        cls,
        result: dict[str, Any],
        metadata: ToolResultMetadata | None = None,
    ) -> StructuredToolResult:
        """从旧版 ToolResult 创建结构化结果。

        Args:
            result: 旧版 ToolResult 字典
            metadata: 元数据

        Returns:
            结构化结果
        """
        return cls(
            success=result.get("success", False),
            content=result.get("content", ""),
            error=result.get("error"),
            metadata=metadata or ToolResultMetadata(),
        )

    def get_display_text(self) -> str:
        """获取用于 UI 展示的文本。

        Returns:
            展示文本
        """
        if self.display:
            return self.display

        if self.error:
            return f"Error: {self.error}"

        if self.is_truncated:
            lines = self.content.split("\n")
            preview = "\n".join(lines[:5])
            if len(lines) > 5:
                preview += f"\n... (truncated, {self.truncated_reason or 'output exceeded limit'})"
            return preview

        # 返回内容的前几行作为预览
        lines = self.content.split("\n")
        preview = "\n".join(lines[:10])
        if len(lines) > 10:
            preview += f"\n... ({len(lines) - 10} more lines)"
        return preview