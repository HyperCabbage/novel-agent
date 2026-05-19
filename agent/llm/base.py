"""大模型提供商基类。"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from typing import Any, Protocol, TypeAlias

from agent.core.interfaces import Tool
from agent.core.retry import RetryConfig, RetryExhaustedError, is_retryable_exception
from agent.core.types import LLMResponse, Message, StreamDelta

ToolLike: TypeAlias = Tool | dict[str, Any]


class RateLimiterProtocol(Protocol):
    async def acquire_async(self) -> float: ...


class LLMClientBase(ABC):
    """不同提供商客户端需要实现的最小接口。"""

    def __init__(
        self,
        api_key: str,
        api_base: str,
        model: str,
        retry_config: RetryConfig | None = None,
        rate_limiter: RateLimiterProtocol | None = None,
    ):
        self.api_key = api_key
        self.api_base = api_base
        self.model = model
        self.retry_config = retry_config or RetryConfig()
        self.retry_callback = None
        self.rate_limiter = rate_limiter

    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolLike] | None = None,
    ) -> LLMResponse:
        """根据统一消息和工具列表生成统一模型响应。"""
        request_params = self._prepare_request(messages, tools)

        async def _do_request():
            if self.rate_limiter is not None:
                await self.rate_limiter.acquire_async()
            return await self._make_api_request(**request_params)

        if not self.retry_config.enabled:
            response = await _do_request()
            return self._parse_response(response)

        last_exception: Exception | None = None
        for attempt in range(self.retry_config.max_retries + 1):
            try:
                response = await _do_request()
                return self._parse_response(response)
            except Exception as exc:
                if not is_retryable_exception(exc, self.retry_config):
                    raise
                last_exception = exc
                if attempt >= self.retry_config.max_retries:
                    raise RetryExhaustedError(exc, attempt + 1) from exc
                if self.retry_callback is not None:
                    self.retry_callback(exc, attempt + 1)
                await asyncio.sleep(self.retry_config.calculate_delay(attempt))

        if last_exception is not None:
            raise last_exception
        raise RuntimeError("Retry loop exited unexpectedly")

    @abstractmethod
    def _prepare_request(
        self,
        messages: list[Message],
        tools: list[ToolLike] | None = None,
    ) -> dict[str, Any]:
        """准备提供商专属请求参数。"""

    @abstractmethod
    async def _make_api_request(self, **request_params: Any) -> Any:
        """执行一次提供商接口请求。"""

    @abstractmethod
    def _parse_response(self, response: Any) -> LLMResponse:
        """把提供商响应解析为统一模型响应。"""

    @abstractmethod
    def _convert_messages(self, messages: list[Message]) -> tuple[str | None, list[dict[str, Any]]]:
        """把核心消息转换为提供商专属消息格式。"""

    async def stream(
        self,
        messages: list[Message],
        tools: list[ToolLike] | None = None,
    ) -> AsyncGenerator[StreamDelta, None]:
        """流式生成，异步迭代器逐块产出 delta。"""
        request_params = self._prepare_request(messages, tools)

        try:
            async for chunk in self._stream_api_request(**request_params):
                delta = self._parse_stream_chunk(chunk)
                if delta is not None:
                    yield delta
        except Exception as exc:
            if not is_retryable_exception(exc, self.retry_config):
                raise
            raise

    async def _stream_api_request(self, **request_params: Any) -> AsyncGenerator[Any, None]:
        """执行流式请求，默认实现为未支持。"""
        raise NotImplementedError("Streaming is not implemented for this client.")

    def _parse_stream_chunk(self, chunk: Any) -> StreamDelta | None:
        """解析单个 SSE chunk，默认实现为未支持。"""
        raise NotImplementedError("Streaming is not implemented for this client.")
