"""Sprite 应用服务层。

该层负责运行时装配、初始化、命令处理和历史信息，供 Textual TUI 或未来其他入口复用。
"""

from .runtime import (
    RuntimeBundle,
    RuntimeConfigContext,
    RuntimePaths,
    RuntimeServices,
    build_runtime,
    check_config,
    load_app_config,
)

__all__ = [
    "RuntimeBundle",
    "RuntimePaths",
    "RuntimeConfigContext",
    "RuntimeServices",
    "build_runtime",
    "check_config",
    "load_app_config",
]
