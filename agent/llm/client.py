"""大模型客户端工厂与统一入口。"""

import logging
from collections.abc import AsyncGenerator

from agent.config.defaults import DEFAULT_API_BASE, DEFAULT_MODEL, DEFAULT_PROVIDER
from agent.core.retry import RetryConfig
from agent.core.types import LLMProvider, LLMResponse, Message, StreamDelta

from .anthropic import AnthropicClient
from .base import LLMClientBase, RateLimiterProtocol, ToolLike
from .openai import OpenAIClient

logger = logging.getLogger(__name__)


class LLMClient:
    """根据提供商选择具体客户端的统一入口。"""

    def __init__(
        self,
        api_key: str,
        provider: LLMProvider | str = DEFAULT_PROVIDER,
        api_base: str = DEFAULT_API_BASE,
        model: str = DEFAULT_MODEL,
        max_tokens: int | None = None,
        retry_config: RetryConfig | None = None,
        rate_limiter: RateLimiterProtocol | None = None,
        timeout: float = 300.0,
    ):
        """初始化模型客户端，并创建对应提供商实例。"""
        provider = LLMProvider(provider)
        self.provider = provider
        self.api_key = api_key
        api_base = api_base or DEFAULT_API_BASE
        model = model or DEFAULT_MODEL

        self.model = model
        self.retry_config = retry_config or RetryConfig()
        self.rate_limiter = rate_limiter

        full_api_base = api_base.rstrip("/")

        self.api_base = full_api_base
        # 提供商选择只发生在这里，智能体主循环不需要知道具体开发包。
        self._client: LLMClientBase
        if provider == LLMProvider.ANTHROPIC:
            self._client = AnthropicClient(
                api_key=api_key,
                api_base=full_api_base,
                model=model,
                **({"max_tokens": max_tokens} if max_tokens is not None else {}),
                retry_config=retry_config,
                rate_limiter=rate_limiter,
                timeout=timeout,
            )
        elif provider == LLMProvider.OPENAI:
            self._client = OpenAIClient(
                api_key=api_key,
                api_base=full_api_base,
                model=model,
                retry_config=retry_config,
                rate_limiter=rate_limiter,
                timeout=timeout,
            )
        else:
            raise ValueError(f"Unsupported provider: {provider}")

        logger.info("Initialized LLM client with provider: %s, api_base: %s", provider, full_api_base)

    @property
    def retry_callback(self):
        """获取重试回调。"""
        return self._client.retry_callback

    @retry_callback.setter
    def retry_callback(self, value):
        """设置重试回调。"""
        self._client.retry_callback = value

    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolLike] | None = None,
    ) -> LLMResponse:
        """转发到具体提供商生成响应。"""
        return await self._client.generate(messages, tools)

    async def stream(
        self,
        messages: list[Message],
        tools: list[ToolLike] | None = None,
    ) -> AsyncGenerator[StreamDelta, None]:
        """转发到具体提供商生成流式响应。"""
        async for delta in self._client.stream(messages, tools):
            yield delta
