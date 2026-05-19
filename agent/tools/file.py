"""文件工具。

这些类是直接提供给 Agent 的工具适配器，底层通用文本截断逻辑来自 core.text。
"""

from pathlib import Path
from typing import Any

from agent.config.defaults import DEFAULT_READ_MAX_TOKENS
from agent.core.interfaces import Tool, ToolResult
from agent.core.text import truncate_text_by_tokens
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource


class FileToolBase:
    """文件工具共享的工作空间路径解析和边界检查。"""

    def __init__(self, workspace_dir: str = ".", allow_outside_workspace: bool = False):
        self.workspace_dir = Path(workspace_dir).expanduser().resolve()
        self.allow_outside_workspace = allow_outside_workspace

    def _resolve_path(self, path: str) -> Path:
        requested_path = Path(path).expanduser()
        resolved = requested_path.resolve() if requested_path.is_absolute() else (self.workspace_dir / requested_path).resolve()

        if not self.allow_outside_workspace and not resolved.is_relative_to(self.workspace_dir):
            raise ValueError(f"Path is outside workspace: {path}")

        return resolved


class ReadTool(FileToolBase, Tool):
    """读取文件内容。"""

    def __init__(
        self,
        workspace_dir: str = ".",
        allow_outside_workspace: bool = False,
        max_tokens: int = DEFAULT_READ_MAX_TOKENS,
    ):
        """工作空间目录用于解析相对路径。"""
        super().__init__(workspace_dir=workspace_dir, allow_outside_workspace=allow_outside_workspace)
        self.max_tokens = max_tokens

    @property
    def name(self) -> str:
        return "read_file"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.FILESYSTEM,
            risk_level=RiskLevel.READONLY,
            requires_approval=False,
            timeout_seconds=60,
        )

    @property
    def description(self) -> str:
        return (
            "Read file contents from the filesystem. Output always includes line numbers "
            "in format 'LINE_NUMBER|LINE_CONTENT' (1-indexed). Supports reading partial content "
            "by specifying line offset and limit for large files. "
            "You can call this tool multiple times in parallel to read different files simultaneously."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative path to the file",
                },
                "offset": {
                    "type": "integer",
                    "description": "Starting line number (1-indexed). Use for large files to read from specific line",
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of lines to read. Use with offset for large files to read in chunks",
                },
            },
            "required": ["path"],
        }

    async def execute(self, path: str, offset: int | None = None, limit: int | None = None) -> ToolResult:
        """执行文件读取。"""
        try:
            file_path = self._resolve_path(path)

            if not file_path.exists():
                return ToolResult(
                    success=False,
                    content="",
                    error=f"File not found: {path}",
                )

            start = (offset - 1) if offset else 0
            if start < 0:
                start = 0
            numbered_lines = []
            end = (start + limit) if limit else None

            with open(file_path, encoding="utf-8") as f:
                for line_number, line in enumerate(f, start=1):
                    if line_number <= start:
                        continue
                    if end is not None and line_number > end:
                        break
                    line_content = line.rstrip("\n")
                    numbered_lines.append(f"{line_number:6d}|{line_content}")

            content = "\n".join(numbered_lines)

            content = truncate_text_by_tokens(content, self.max_tokens)

            return ToolResult(success=True, content=content)
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))


class WriteTool(FileToolBase, Tool):
    """写入完整文件内容。"""

    def __init__(self, workspace_dir: str = ".", allow_outside_workspace: bool = False):
        """工作空间目录用于解析相对路径。"""
        super().__init__(workspace_dir=workspace_dir, allow_outside_workspace=allow_outside_workspace)

    @property
    def name(self) -> str:
        return "write_file"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.FILESYSTEM,
            risk_level=RiskLevel.WORKSPACE_WRITE,
            requires_approval=False,
            timeout_seconds=60,
        )

    @property
    def description(self) -> str:
        return (
            "Write content to a file. Will overwrite existing files completely. "
            "For existing files, you should read the file first using read_file. "
            "Prefer editing existing files over creating new ones unless explicitly needed."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative path to the file",
                },
                "content": {
                    "type": "string",
                    "description": "Complete content to write (will replace existing content)",
                },
            },
            "required": ["path", "content"],
        }

    async def execute(self, path: str, content: str) -> ToolResult:
        """执行文件写入。"""
        try:
            file_path = self._resolve_path(path)

            file_path.parent.mkdir(parents=True, exist_ok=True)

            file_path.write_text(content, encoding="utf-8")
            return ToolResult(success=True, content=f"Successfully wrote to {file_path}")
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))


class EditTool(FileToolBase, Tool):
    """通过精确字符串替换编辑文件。"""

    def __init__(self, workspace_dir: str = ".", allow_outside_workspace: bool = False):
        """工作空间目录用于解析相对路径。"""
        super().__init__(workspace_dir=workspace_dir, allow_outside_workspace=allow_outside_workspace)

    @property
    def name(self) -> str:
        return "edit_file"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.FILESYSTEM,
            risk_level=RiskLevel.WORKSPACE_WRITE,
            requires_approval=False,
            timeout_seconds=60,
        )

    @property
    def description(self) -> str:
        return (
            "Perform exact string replacement in a file. The old_str must match exactly "
            "and appear uniquely in the file, otherwise the operation will fail. "
            "You must read the file first before editing. Preserve exact indentation from the source."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative path to the file",
                },
                "old_str": {
                    "type": "string",
                    "description": "Exact string to find and replace (must be unique in file)",
                },
                "new_str": {
                    "type": "string",
                    "description": "Replacement string (use for refactoring, renaming, etc.)",
                },
            },
            "required": ["path", "old_str", "new_str"],
        }

    async def execute(self, path: str, old_str: str, new_str: str) -> ToolResult:
        """执行精确替换编辑。"""
        try:
            file_path = self._resolve_path(path)

            if not file_path.exists():
                return ToolResult(
                    success=False,
                    content="",
                    error=f"File not found: {path}",
                )

            content = file_path.read_text(encoding="utf-8")

            match_count = content.count(old_str)
            if match_count == 0:
                return ToolResult(
                    success=False,
                    content="",
                    error=f"Text not found in file: {old_str}",
                )
            if match_count > 1:
                return ToolResult(
                    success=False,
                    content="",
                    error=f"Text must appear exactly once, found {match_count} matches: {old_str}",
                )

            new_content = content.replace(old_str, new_str)
            file_path.write_text(new_content, encoding="utf-8")

            return ToolResult(success=True, content=f"Successfully edited {file_path}")
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))
