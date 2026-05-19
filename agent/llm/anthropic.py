"""Anthropic 协议客户端实现。"""

import json
import logging
from collections.abc import AsyncGenerator
from contextlib import suppress
from typing import Any

import anthropic

from agent.config.defaults import DEFAULT_ANTHROPIC_MAX_TOKENS
from agent.core.retry import RetryConfig
from agent.core.types import (
    FunctionCall,
    LLMResponse,
    Message,
    StreamDelta,
    TokenUsage,
    ToolCall,
)

from .base import LLMClientBase, RateLimiterProtocol, ToolLike

logger = logging.getLogger(__name__)


class AnthropicClient(LLMClientBase):
    """使用官方 Anthropic 开发包的提供商客户端。"""

    def __init__(
        self,
        api_key: str,
        api_base: str = "https://api.anthropic.com",
        model: str = "claude-sonnet-4-5",
        max_tokens: int = DEFAULT_ANTHROPIC_MAX_TOKENS,
        retry_config: RetryConfig | None = None,
        rate_limiter: RateLimiterProtocol | None = None,
        timeout: float = 300.0,
    ):
        """初始化 Anthropic 客户端。"""
        super().__init__(api_key, api_base, model, retry_config, rate_limiter)
        self.max_tokens = max_tokens
        self._stream_tool_buffers: dict[int, dict[str, Any]] = {}
        self._stream_tool_block_map: dict[int, int] = {}

        import httpx
        httpx_timeout = httpx.Timeout(timeout)

        self.client = anthropic.AsyncAnthropic(
            base_url=api_base,
            api_key=api_key,
            default_headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx_timeout,
        )

    async def _make_api_request(
        self,
        system_message: str | None,
        api_messages: list[dict[str, Any]],
        tools: list[ToolLike] | None = None,
    ) -> anthropic.types.Message:
        """执行一次 Anthropic 接口请求。"""
        params = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": api_messages,
        }

        if system_message:
            params["system"] = system_message

        if tools:
            params["tools"] = self._convert_tools(tools)

        return await self.client.messages.create(**params)

    def _convert_tools(self, tools: list[ToolLike]) -> list[dict[str, Any]]:
        """把工具对象转换为 Anthropic 工具结构。"""
        result = []
        for tool in tools:
            if isinstance(tool, dict):
                result.append(tool)
            elif hasattr(tool, "to_schema"):
                result.append(tool.to_schema())
            else:
                raise TypeError(f"Unsupported tool type: {type(tool)}")
        return result

    def _convert_messages(self, messages: list[Message]) -> tuple[str | None, list[dict[str, Any]]]:
        """把核心消息列表转换为 Anthropic 消息格式。"""
        system_message = None
        api_messages = []

        for msg in messages:
            if msg.role == "system":
                system_message = msg.content
                continue

            if msg.role in ["user", "assistant"]:
                if msg.role == "assistant" and (msg.thinking or msg.tool_calls):
                    content_blocks = []

                    if msg.thinking:
                        content_blocks.append({"type": "thinking", "thinking": msg.thinking})

                    if msg.content:
                        content_blocks.append({"type": "text", "text": msg.content})

                    if msg.tool_calls:
                        for tool_call in msg.tool_calls:
                            content_blocks.append(
                                {
                                    "type": "tool_use",
                                    "id": tool_call.id,
                                    "name": tool_call.function.name,
                                    "input": tool_call.function.arguments,
                                }
                            )

                    api_messages.append({"role": "assistant", "content": content_blocks})
                else:
                    api_messages.append({"role": msg.role, "content": msg.content})

            elif msg.role == "tool":
                api_messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": msg.tool_call_id,
                                "content": msg.content,
                            }
                        ],
                    }
                )

        return system_message, api_messages

    def _prepare_request(
        self,
        messages: list[Message],
        tools: list[ToolLike] | None = None,
    ) -> dict[str, Any]:
        """准备 Anthropic 请求参数。"""
        system_message, api_messages = self._convert_messages(messages)
        return {
            "system_message": system_message,
            "api_messages": api_messages,
            "tools": tools,
        }

    def _parse_response(self, response: anthropic.types.Message) -> LLMResponse:
        """把 Anthropic 响应解析为统一模型响应。"""
        text_content = ""
        thinking_content = ""
        tool_calls = []

        for block in response.content:
            if block.type == "text":
                text_content += block.text
            elif block.type == "thinking":
                thinking_content += block.thinking
            elif block.type == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block.id,
                        type="function",
                        function=FunctionCall(
                            name=block.name,
                            arguments=block.input,
                        ),
                    )
                )

        usage = None
        if hasattr(response, "usage") and response.usage:
            input_tokens = response.usage.input_tokens or 0
            output_tokens = response.usage.output_tokens or 0
            cache_read_tokens = getattr(response.usage, "cache_read_input_tokens", 0) or 0
            cache_creation_tokens = getattr(response.usage, "cache_creation_input_tokens", 0) or 0
            total_input_tokens = input_tokens + cache_read_tokens + cache_creation_tokens
            usage = TokenUsage(
                prompt_tokens=total_input_tokens,
                completion_tokens=output_tokens,
                total_tokens=total_input_tokens + output_tokens,
            )

        return LLMResponse(
            content=text_content,
            thinking=thinking_content if thinking_content else None,
            tool_calls=tool_calls if tool_calls else None,
            finish_reason=response.stop_reason or "stop",
            usage=usage,
        )

    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolLike] | None = None,
    ) -> LLMResponse:
        """生成统一响应。"""
        return await super().generate(messages, tools)

    async def _stream_api_request(
        self,
        system_message: str | None,
        api_messages: list[dict[str, Any]],
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[Any, None]:
        """执行 Anthropic SSE 流式请求。"""
        self._stream_tool_buffers = {}
        self._stream_tool_block_map = {}
        params = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": api_messages,
            "stream": True,
        }

        if system_message:
            params["system"] = system_message

        if tools:
            params["tools"] = self._convert_tools(tools)

        stream = await self.client.messages.create(**params)
        async for chunk in stream:
            yield chunk

    def _parse_stream_chunk(self, chunk: Any) -> StreamDelta | None:
        """解析 Anthropic SSE chunk。"""
        content_delta = None
        thinking_delta = None
        tool_calls_delta = None
        finish_reason = None
        usage_delta = None

        chunk_type = getattr(chunk, "type", None)

        if chunk_type == "content_block_start" and hasattr(chunk, "content_block") and chunk.content_block:
            block = chunk.content_block
            block_type = getattr(block, "type", None)

            if block_type == "text":
                content_delta = getattr(block, "text", None)
            elif block_type == "thinking":
                thinking_delta = getattr(block, "thinking", None)
            elif block_type == "tool_use":
                block_index = int(getattr(chunk, "index", 0))
                tool_index = len(self._stream_tool_buffers)
                self._stream_tool_block_map[block_index] = tool_index
                self._stream_tool_buffers[tool_index] = {
                    "id": getattr(block, "id", ""),
                    "name": getattr(block, "name", ""),
                    "arguments_buffer": "",
                    "arguments": getattr(block, "input", {}) or {},
                }
                tool_calls_delta = [self._build_tool_delta(tool_index)]

        if chunk_type == "content_block_delta" and hasattr(chunk, "delta") and chunk.delta:
            delta = chunk.delta
            delta_type = getattr(delta, "type", None)

            if delta_type == "text_delta":
                content_delta = getattr(delta, "text", None)
            elif delta_type == "thinking_delta":
                thinking_delta = getattr(delta, "thinking", None)
            elif delta_type == "input_json_delta":
                block_index = int(getattr(chunk, "index", 0))
                index = self._stream_tool_block_map.setdefault(block_index, len(self._stream_tool_buffers))
                buffer = self._stream_tool_buffers.setdefault(
                    index,
                    {"id": "", "name": "", "arguments_buffer": "", "arguments": {}},
                )
                buffer["arguments_buffer"] += getattr(delta, "partial_json", "")
                with suppress(json.JSONDecodeError):
                    buffer["arguments"] = json.loads(buffer["arguments_buffer"])
                tool_calls_delta = [self._build_tool_delta(index)]

        if chunk_type in {"message_delta", "message_stop"} and hasattr(chunk, "usage") and chunk.usage:
            input_tokens = getattr(chunk.usage, "input_tokens", 0) or 0
            output_tokens = getattr(chunk.usage, "output_tokens", 0) or 0
            cache_read = getattr(chunk.usage, "cache_read_input_tokens", 0) or 0
            cache_create = getattr(chunk.usage, "cache_creation_input_tokens", 0) or 0
            total_input = input_tokens + cache_read + cache_create
            usage_delta = TokenUsage(
                prompt_tokens=total_input,
                completion_tokens=output_tokens,
                total_tokens=total_input + output_tokens,
            )

        if chunk_type == "message_delta" and hasattr(chunk, "delta") and chunk.delta:
            stop_reason = getattr(chunk.delta, "stop_reason", None)
            if stop_reason == "tool_use":
                finish_reason = "tool_calls"
            elif stop_reason == "end_turn":
                finish_reason = "stop"
            elif stop_reason:
                finish_reason = stop_reason

        return StreamDelta(
            content_delta=content_delta,
            thinking_delta=thinking_delta,
            tool_calls_delta=tool_calls_delta,
            usage_delta=usage_delta,
            finish_reason=finish_reason,
        )

    def _build_tool_delta(self, index: int) -> dict[str, Any]:
        """构建统一的工具调用增量结构。"""
        buffer = self._stream_tool_buffers[index]
        return {
            "index": index,
            "id": buffer["id"],
            "function": {
                "name": buffer["name"],
                "arguments": buffer["arguments"],
            },
        }
