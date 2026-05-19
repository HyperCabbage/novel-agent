"""通用异步重试机制。"""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)

T = TypeVar("T")


class RetryConfig(BaseModel):
    """重试策略配置。"""

    enabled: bool = True
    max_retries: int = 3
    initial_delay: float = 1.0
    max_delay: float = 60.0
    exponential_base: float = 2.0
    retryable_exceptions: tuple[type[Exception], ...] = (Exception,)

    model_config = ConfigDict(arbitrary_types_allowed=True)

    def calculate_delay(self, attempt: int) -> float:
        """按指数退避计算下一次等待时间。"""
        delay = self.initial_delay * (self.exponential_base**attempt)
        return min(delay, self.max_delay)


class RetryExhaustedError(Exception):
    """重试耗尽后抛出的明确异常。"""

    def __init__(self, last_exception: Exception, attempts: int):
        self.last_exception = last_exception
        self.attempts = attempts
        super().__init__(f"Retry failed after {attempts} attempts. Last error: {last_exception}")


def is_retryable_exception(error: Exception, config: RetryConfig) -> bool:
    """判断异常是否允许重试。"""
    return isinstance(error, config.retryable_exceptions)


async def wait_before_retry(config: RetryConfig, attempt: int) -> None:
    """在下一次重试前等待。"""
    await asyncio.sleep(config.calculate_delay(attempt))


def async_retry(
    config: RetryConfig | None = None,
    on_retry: Callable[[Exception, int], None] | None = None,
) -> Callable:
    """为异步函数增加可配置的重试包装。"""
    retry_config = config or RetryConfig()

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            if not retry_config.enabled:
                return await func(*args, **kwargs)

            last_exception: Exception | None = None
            for attempt in range(retry_config.max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                except Exception as exc:
                    if not is_retryable_exception(exc, retry_config):
                        raise
                    last_exception = exc
                    if attempt >= retry_config.max_retries:
                        logger.error("Function %s retry failed after %s retries", func.__name__, retry_config.max_retries)
                        raise RetryExhaustedError(exc, attempt + 1) from exc
                    logger.warning(
                        "Function %s call %s failed: %s, retrying attempt %s after %.2f seconds",
                        func.__name__,
                        attempt + 1,
                        exc,
                        attempt + 2,
                        retry_config.calculate_delay(attempt),
                    )
                    if on_retry is not None:
                        on_retry(exc, attempt + 1)
                    await wait_before_retry(retry_config, attempt)

            if last_exception is not None:
                raise last_exception
            raise RuntimeError("Retry wrapper exited unexpectedly")

        return wrapper

    return decorator
