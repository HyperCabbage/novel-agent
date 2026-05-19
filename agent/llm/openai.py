"""OpenAI 协议客户端实现。"""

import json
import logging
from collections.abc import AsyncGenerator
from contextlib import suppress
from typing import Any

from openai import AsyncOpenAI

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


class OpenAIClient(LLMClientBase):
    """使用官方 OpenAI 开发包的提供商客户端。"""

    def __init__(
        self,
        api_key: str,
        api_base: str = "https://api.openai.com/v1",
        model: str = "gpt-4.1",
        retry_config: RetryConfig | None = None,
        rate_limiter: RateLimiterProtocol | None = None,
        timeout: float = 300.0,
    ):
        """初始化 OpenAI 提供商客户端。"""
        super().__init__(api_key, api_base, model, retry_config, rate_limiter)
        self._stream_content_buffer = ""
        self._stream_reasoning_buffer = ""
        self._stream_tool_buffers: dict[int, dict[str, Any]] = {}
        # 显式创建 http client，避免自动检测 proxies
        import httpx
        http_client = httpx.AsyncClient(timeout=timeout)

        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=api_base,
            http_client=http_client,
        )

    async def _make_api_request(
        self,
        api_messages: list[dict[str, Any]],
        tools: list[ToolLike] | None = None,
    ) -> Any:
        """执行一次 OpenAI 对话补全请求。"""
        params = {
            "model": self.model,
            "messages": api_messages,
            "extra_body": {"reasoning_split": True},
        }

        if tools:
            params["tools"] = self._convert_tools(tools)
            params["tool_choice"] = "auto"

        return await self.client.chat.completions.create(**params)

    def _convert_tools(self, tools: list[ToolLike]) -> list[dict[str, Any]]:
        """把工具对象转换为 OpenAI 函数工具结构。"""
        result = []
        for tool in tools:
            if isinstance(tool, dict):
                if tool.get("type") == "function":
                    result.append(tool)
                else:
                    result.append(
                        {
                            "type": "function",
                            "function": {
                                "name": tool["name"],
                                "description": tool["description"],
                                "parameters": tool["input_schema"],
                            },
                        }
                    )
            elif hasattr(tool, "to_openai_schema"):
                result.append(tool.to_openai_schema())
            else:
                raise TypeError(f"Unsupported tool type: {type(tool)}")
        return result

    def _convert_messages(self, messages: list[Message]) -> tuple[str | None, list[dict[str, Any]]]:
        """把核心消息列表转换为 OpenAI 消息格式。"""
        api_messages = []

        for msg in messages:
            if msg.role == "system":
                api_messages.append({"role": "system", "content": msg.content})
                continue

            if msg.role == "user":
                api_messages.append({"role": "user", "content": msg.content})

            elif msg.role == "assistant":
                assistant_msg: dict[str, Any] = {"role": "assistant"}

                if msg.content:
                    assistant_msg["content"] = msg.content

                if msg.tool_calls:
                    tool_calls_list = []
                    for tool_call in msg.tool_calls:
                        tool_calls_list.append(
                            {
                                "id": tool_call.id,
                                "type": "function",
                                "function": {
                                    "name": tool_call.function.name,
                                    "arguments": json.dumps(tool_call.function.arguments),
                                },
                            }
                        )
                    assistant_msg["tool_calls"] = tool_calls_list

                if msg.thinking:
                    assistant_msg["reasoning_details"] = [{"text": msg.thinking}]

                api_messages.append(assistant_msg)

            elif msg.role == "tool":
                api_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id,
                        "content": msg.content,
                    }
                )

        return None, api_messages

    def _prepare_request(
        self,
        messages: list[Message],
        tools: list[ToolLike] | None = None,
    ) -> dict[str, Any]:
        """准备 OpenAI 请求参数。"""
        _, api_messages = self._convert_messages(messages)
        return {
            "api_messages": api_messages,
            "tools": tools,
        }

    def _parse_response(self, response: Any) -> LLMResponse:
        """把 OpenAI 响应解析为统一模型响应。"""
        message = response.choices[0].message
        text_content = message.content or ""

        thinking_content = ""
        if hasattr(message, "reasoning_details") and message.reasoning_details:
            for detail in message.reasoning_details:
                if hasattr(detail, "text"):
                    thinking_content += detail.text

        tool_calls = []
        if message.tool_calls:
            for tool_call in message.tool_calls:
                arguments = json.loads(tool_call.function.arguments)
                tool_calls.append(
                    ToolCall(
                        id=tool_call.id,
                        type="function",
                        function=FunctionCall(
                            name=tool_call.function.name,
                            arguments=arguments,
                        ),
                    )
                )

        usage = None
        if hasattr(response, "usage") and response.usage:
            usage = TokenUsage(
                prompt_tokens=response.usage.prompt_tokens or 0,
                completion_tokens=response.usage.completion_tokens or 0,
                total_tokens=response.usage.total_tokens or 0,
            )

        return LLMResponse(
            content=text_content,
            thinking=thinking_content if thinking_content else None,
            tool_calls=tool_calls if tool_calls else None,
            finish_reason="stop",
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
        api_messages: list[dict[str, Any]],
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[Any, None]:
        """执行 OpenAI SSE 流式请求。"""
        self._stream_content_buffer = ""
        self._stream_reasoning_buffer = ""
        self._stream_tool_buffers = {}
        params = {
            "model": self.model,
            "messages": api_messages,
            "stream": True,
            "extra_body": {"reasoning_split": True},
        }

        if tools:
            params["tools"] = self._convert_tools(tools)

        stream = await self.client.chat.completions.create(**params)
        async for chunk in stream:
            yield chunk

    def _parse_stream_chunk(self, chunk: Any) -> StreamDelta | None:
        """解析 OpenAI SSE chunk。"""
        if not chunk.choices:
            return None

        choice = chunk.choices[0]
        delta = choice.delta

        finish_reason = None
        if hasattr(choice, "finish_reason") and choice.finish_reason:
            finish_reason = choice.finish_reason

        usage_delta = None
        if hasattr(chunk, "usage") and chunk.usage:
            usage_delta = TokenUsage(
                prompt_tokens=chunk.usage.prompt_tokens or 0,
                completion_tokens=chunk.usage.completion_tokens or 0,
                total_tokens=chunk.usage.total_tokens or 0,
            )

        if delta is None and finish_reason is None and usage_delta is None:
            return None

        content_delta = None
        if delta and hasattr(delta, "content"):
            content_delta = self._extract_incremental_text(
                getattr(delta, "content", None),
                is_reasoning=False,
            )

        thinking_delta = None
        if delta and hasattr(delta, "reasoning_details") and delta.reasoning_details:
            full_reasoning = ""
            for detail in delta.reasoning_details:
                if isinstance(detail, dict) and "text" in detail:
                    full_reasoning += str(detail["text"])
                elif hasattr(detail, "text"):
                    full_reasoning += str(detail.text)
            thinking_delta = self._extract_incremental_text(full_reasoning, is_reasoning=True)

        tool_calls_delta = None
        if delta and hasattr(delta, "tool_calls") and delta.tool_calls:
            tool_calls_delta = []
            for position, tool_call in enumerate(delta.tool_calls):
                tool_calls_delta.append(self._update_tool_call_buffer(tool_call, position))

        return StreamDelta(
            content_delta=content_delta,
            thinking_delta=thinking_delta if thinking_delta else None,
            tool_calls_delta=tool_calls_delta,
            usage_delta=usage_delta,
            finish_reason=finish_reason,
        )

    def _extract_incremental_text(self, text: str | None, *, is_reasoning: bool) -> str | None:
        """兼容累计流与增量流，提取新增片段。"""
        if not text:
            return None

        buffer = self._stream_reasoning_buffer if is_reasoning else self._stream_content_buffer
        if buffer and text.startswith(buffer):
            new_text = text[len(buffer) :]
            updated_buffer = text
        else:
            new_text = text
            updated_buffer = buffer + text

        if is_reasoning:
            self._stream_reasoning_buffer = updated_buffer
        else:
            self._stream_content_buffer = updated_buffer
        return new_text

    def _update_tool_call_buffer(self, tool_call: Any, fallback_index: int) -> dict[str, Any]:
        """聚合 OpenAI 原生工具调用流。"""
        index = int(getattr(tool_call, "index", fallback_index))
        buffer = self._stream_tool_buffers.setdefault(
            index,
            {
                "id": "",
                "name": "",
                "arguments_buffer": "",
                "arguments": {},
            },
        )

        tool_call_id = getattr(tool_call, "id", None)
        if tool_call_id:
            buffer["id"] = tool_call_id

        function = getattr(tool_call, "function", None)
        if function is not None:
            function_name = getattr(function, "name", None)
            if function_name:
                buffer["name"] = function_name

            arguments_fragment = getattr(function, "arguments", None)
            if arguments_fragment is not None:
                buffer["arguments_buffer"] = self._merge_stream_text(
                    buffer["arguments_buffer"],
                    str(arguments_fragment),
                )
                with suppress(json.JSONDecodeError):
                    buffer["arguments"] = json.loads(buffer["arguments_buffer"])

        return {
            "index": index,
            "id": buffer["id"],
            "function": {
                "name": buffer["name"],
                "arguments": buffer["arguments"],
            },
        }

    @staticmethod
    def _merge_stream_text(existing: str, fragment: str) -> str:
        """兼容累计式与增量式文本分片。"""
        if not fragment:
            return existing
        if existing and fragment.startswith(existing):
            return fragment
        return existing + fragment
