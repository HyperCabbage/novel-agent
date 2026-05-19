"""日志子系统常量定义。"""

from __future__ import annotations

from pathlib import Path

DEFAULT_LOG_DIR = Path.home() / ".sprite" / "logs"
SENSITIVE_KEYWORDS = ("api_key", "authorization", "token", "password", "secret", "credential")
