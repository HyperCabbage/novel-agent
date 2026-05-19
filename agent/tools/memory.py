"""记忆工具适配器。

工具层负责把 memory.store 的能力包装成模型可调用的 Tool。
memory 模块本身不依赖 Agent 工具协议，从而保持可复用。
"""

from typing import Any

from agent.config.defaults import DEFAULT_MEMORY_RECALL_LIMIT
from agent.core.interfaces import Tool, ToolResult
from agent.memory import JsonMemoryStore
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource


class RecordMemoryTool(Tool):
    """记录一条持久化记忆的工具。"""

    def __init__(self, memory_file: str | None = None):
        self.store = JsonMemoryStore(memory_file)

    @property
    def name(self) -> str:
        return "record_memory"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.MEMORY,
            risk_level=RiskLevel.WORKSPACE_WRITE,
            requires_approval=False,
            timeout_seconds=30,
        )

    @property
    def description(self) -> str:
        return (
            "Record important information as persistent memory for future reference. "
            "Use this to record key facts, user preferences, decisions, or context "
            "that should be recalled later in the agent execution chain. Each memory is timestamped."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "The information to record as memory. Be concise but specific.",
                },
                "category": {
                    "type": "string",
                    "description": "Optional category/tag for this note (e.g., 'user_preference', 'project_info', 'decision')",
                },
            },
            "required": ["content"],
        }

    async def execute(self, content: str, category: str = "general") -> ToolResult:
        """写入一条记忆。"""
        try:
            note = self.store.add_note(content=content, category=category)
            return ToolResult(success=True, content=f"Recorded memory {note.id}: {content} (category: {category})")
        except Exception as exc:
            return ToolResult(success=False, content="", error=f"Failed to record memory: {str(exc)}")


class RecallMemoryTool(Tool):
    """读取持久化记忆的工具。"""

    def __init__(self, memory_file: str | None = None):
        self.store = JsonMemoryStore(memory_file)

    @property
    def name(self) -> str:
        return "recall_memory"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.MEMORY,
            risk_level=RiskLevel.READONLY,
            requires_approval=False,
            timeout_seconds=30,
        )

    @property
    def description(self) -> str:
        return (
            "Recall recently recorded persistent memories. "
            "Use this to retrieve important information, context, or decisions "
            "from earlier in the session or previous agent execution chains."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "Optional: filter memories by category",
                },
                "limit": {
                    "type": "integer",
                    "description": f"Maximum number of recent memories to return. Defaults to {DEFAULT_MEMORY_RECALL_LIMIT}.",
                },
            },
        }

    async def execute(self, category: str | None = None, limit: int = DEFAULT_MEMORY_RECALL_LIMIT) -> ToolResult:
        """读取记忆，并格式化成模型容易理解的文本。"""
        try:
            notes = self.store.list_notes(category=category, limit=limit)
            if not notes:
                if category:
                    return ToolResult(success=True, content=f"No memories found in category: {category}")
                return ToolResult(success=True, content="No memories recorded yet.")

            formatted = []
            for idx, note in enumerate(notes, 1):
                formatted.append(f"{idx}. [{note.category}] {note.content}\n   (id: {note.id}, recorded at {note.timestamp.isoformat()})")

            return ToolResult(success=True, content="Recorded Memories:\n" + "\n".join(formatted))
        except Exception as exc:
            return ToolResult(success=False, content="", error=f"Failed to recall memories: {str(exc)}")
