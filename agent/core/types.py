"""智能体运行时共享数据类型。

这里的类型是底层契约：核心、模型、工具和智能体主循环都会依赖它们。
本模块不依赖任何供应商开发包，也不包含工具执行逻辑，保证类型可以被安全复用。
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class LLMProvider(str, Enum):
    """当前支持的模型协议类型。"""

    ANTHROPIC = "anthropic"
    OPENAI = "openai"


class FunctionCall(BaseModel):
    """模型请求调用工具时给出的函数调用信息。"""

    name: str
    arguments: dict[str, Any]


class ToolCall(BaseModel):
    """统一后的工具调用结构，供不同模型提供商共用。"""

    id: str
    type: str
    function: FunctionCall


class Message(BaseModel):
    """智能体内部统一消息格式。

    提供商适配层负责把该结构转换成 Anthropic/OpenAI 等外部协议格式。
    """

    role: str
    content: str | list[dict[str, Any]]
    thinking: str | None = None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    name: str | None = None


class TokenUsage(BaseModel):
    """模型调用返回的词元用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class LLMResponse(BaseModel):
    """统一后的模型响应结构。"""

    content: str
    thinking: str | None = None
    tool_calls: list[ToolCall] | None = None
    finish_reason: str
    usage: TokenUsage | None = None


@dataclass
class StreamDelta:
    """流式增量数据。"""

    content_delta: str | None = None
    thinking_delta: str | None = None
    tool_calls_delta: list[dict] | None = None
    usage_delta: TokenUsage | None = None
    finish_reason: str | None = None


class AgentEventType(str, Enum):
    """供展示层消费的智能体运行时事件名称。"""

    LOG_FILE = "log_file"
    STEP_STARTED = "step_started"
    SUMMARY_STARTED = "summary_started"
    SUMMARY_COMPLETED = "summary_completed"
    THINKING = "thinking"
    ASSISTANT_MESSAGE = "assistant_message"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    STEP_COMPLETED = "step_completed"
    ERROR = "error"
    CANCELLED = "cancelled"
    DONE = "done"
    # 流式事件类型
    STREAMING_STARTED = "streaming_started"
    STREAMING_CONTENT_DELTA = "streaming_content_delta"
    STREAMING_THINKING_DELTA = "streaming_thinking_delta"
    STREAMING_TOOL_CALLS_DELTA = "streaming_tool_calls_delta"
    STREAMING_USAGE = "streaming_usage"
    STREAMING_FINISHED = "streaming_finished"
    STREAMING_ERROR = "streaming_error"


class AgentEvent(BaseModel):
    """智能体向展示层发出的结构化运行时事件。"""

    type: AgentEventType
    content: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


AgentEventHandler = Callable[[AgentEvent], Any]
