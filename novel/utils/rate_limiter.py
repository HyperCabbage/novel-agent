"""请求限流模块，避免 API 速率限制。"""

import asyncio
import time
from dataclasses import dataclass, field
from threading import Lock


@dataclass
class RateLimitConfig:
    requests_per_minute: int = 30
    requests_per_second: float = 2.0
    min_interval: float = 0.5  # 最小请求间隔（秒）
    burst_limit: int = 5  # 突发请求数
    burst_window: float = 10.0  # 突发窗口（秒）


@dataclass
class RequestRecord:
    timestamp: float
    success: bool = True


class RateLimiter:
    def __init__(self, config: RateLimitConfig | None = None):
        self.config = config or RateLimitConfig()
        self._requests: list[RequestRecord] = []
        self._lock = Lock()
        self._last_request_time: float = 0.0

    def acquire(self) -> float:
        with self._lock:
            now = time.time()
            
            self._cleanup_old_requests(now)
            
            wait_time = self._calculate_wait_time(now)
            
            if wait_time > 0:
                time.sleep(wait_time)
                now = time.time()
            
            self._requests.append(RequestRecord(timestamp=now))
            self._last_request_time = now
            
            return wait_time

    async def acquire_async(self) -> float:
        with self._lock:
            now = time.time()
            self._cleanup_old_requests(now)
            wait_time = self._calculate_wait_time(now)
        
        if wait_time > 0:
            await asyncio.sleep(wait_time)
            now = time.time()
        
        with self._lock:
            self._requests.append(RequestRecord(timestamp=now))
            self._last_request_time = now
        
        return wait_time

    def _cleanup_old_requests(self, now: float) -> None:
        cutoff = now - 60.0
        self._requests = [r for r in self._requests if r.timestamp > cutoff]

    def _calculate_wait_time(self, now: float) -> float:
        wait_time = 0.0
        
        min_interval_wait = self.config.min_interval - (now - self._last_request_time)
        if min_interval_wait > 0:
            wait_time = max(wait_time, min_interval_wait)
        
        recent_requests = [r for r in self._requests if r.timestamp > now - 60.0]
        if len(recent_requests) >= self.config.requests_per_minute:
            oldest = min(r.timestamp for r in recent_requests)
            wait_time = max(wait_time, 60.0 - (now - oldest) + 0.1)
        
        burst_requests = [r for r in self._requests if r.timestamp > now - self.config.burst_window]
        if len(burst_requests) >= self.config.burst_limit:
            oldest = min(r.timestamp for r in burst_requests)
            wait_time = max(wait_time, self.config.burst_window - (now - oldest) + 0.1)
        
        return wait_time

    def get_stats(self) -> dict:
        now = time.time()
        with self._lock:
            self._cleanup_old_requests(now)
            recent = [r for r in self._requests if r.timestamp > now - 60.0]
            return {
                "requests_last_minute": len(recent),
                "requests_per_minute_limit": self.config.requests_per_minute,
                "can_request": len(recent) < self.config.requests_per_minute,
            }


_global_rate_limiter: RateLimiter | None = None


def get_rate_limiter(config: RateLimitConfig | None = None) -> RateLimiter:
    global _global_rate_limiter
    if _global_rate_limiter is None:
        _global_rate_limiter = RateLimiter(config)
    return _global_rate_limiter


def set_rate_limiter(config: RateLimitConfig) -> RateLimiter:
    global _global_rate_limiter
    _global_rate_limiter = RateLimiter(config)
    return _global_rate_limiter
