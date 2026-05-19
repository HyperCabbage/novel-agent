"""工具调用追踪模块。

提供 invocation_id 生成、参数脱敏等功能，
用于在工具执行过程中记录完整、可追溯的调用信息。

设计原则（参考 Codex rollout-trace）：
- trace_id/invocation_id 唯一标识
- 原始事件写入，回放时解释
"""

from __future__ import annotations

import uuid
from typing import Any

# 敏感字段名集合（包含常见变体）
SENSITIVE_KEYS = frozenset({
    # 基础敏感词
    "api_key",
    "apikey",
    "api-key",
    "password",
    "passwd",
    "pass",
    "pwd",
    "token",
    "accesstoken",
    "access_token",
    "access-token",
    "refreshtoken",
    "refresh_token",
    "refresh-token",
    "secret",
    "secretkey",
    "secret_key",
    "secret-key",
    "credential",
    "credentials",
    "private_key",
    "privatekey",
    "private-key",
    "auth",
    "authorization",
    "bearer",
    # 常见变体
    "key",
    "sk",
    "pk",
    "auth_token",
    "session_token",
    "jwt",
    "session_id",
    "sessionid",
})


def generate_invocation_id() -> str:
    """生成唯一的 invocation_id。

    格式为 inv_{12位十六进制}，共15个字符。

    Returns:
        invocation_id: 唯一标识字符串
    """
    return f"inv_{uuid.uuid4().hex[:12]}"


def _is_sensitive_key(key: str) -> bool:
    """判断字段名是否疑似包含敏感信息。

    检测逻辑：
    1. 规范化字段名（转小写、去除分隔符）
    2. 检查是否包含敏感关键词

    Args:
        key: 字段名

    Returns:
        True 如果字段疑似敏感
    """
    # 规范化：转小写、去除常见的分隔符
    normalized = key.lower().replace("-", "").replace("_", "").replace(" ", "")

    # 检查是否包含敏感关键词
    for sensitive in SENSITIVE_KEYS:
        # 敏感词也做同样规范化
        sens_normalized = sensitive.lower().replace("-", "").replace("_", "").replace(" ", "")
        if sens_normalized in normalized:
            return True
        # 或者规范化后的敏感词包含在字段名中
        if normalized in sens_normalized and len(normalized) >= 3:
            return True

    return False


# 最大递归深度限制，防止循环引用字典导致栈溢出
MAX_SANITIZE_DEPTH = 32


def sanitize_arguments(args: dict[str, Any], max_depth: int = MAX_SANITIZE_DEPTH) -> tuple[dict[str, Any], bool]:
    """递归脱敏参数中的敏感字段。

    支持：
    - 嵌套字典
    - 列表中的字典
    - 多种敏感字段变体名
    - 防止循环引用导致栈溢出（最大递归深度32层）

    Args:
        args: 原始参数字典
        max_depth: 最大递归深度，默认32层

    Returns:
        (脱敏后的参数, 是否进行了脱敏) 元组
    """
    was_sanitized = False

    def _sanitize_recursive(value: Any, depth: int) -> Any:
        nonlocal was_sanitized

        # 防止递归过深
        if depth > max_depth:
            return value

        if isinstance(value, dict):
            sanitized_dict = {}
            for k, v in value.items():
                if _is_sensitive_key(k):
                    sanitized_dict[k] = "***REDACTED***"
                    was_sanitized = True
                else:
                    sanitized_dict[k] = _sanitize_recursive(v, depth + 1)
            return sanitized_dict

        elif isinstance(value, list):
            return [_sanitize_recursive(item, depth + 1) for item in value]

        else:
            return value

    sanitized = _sanitize_recursive(args, 0)
    return sanitized, was_sanitized


# 结果截断最大长度常量
MAX_RESULT_LENGTH = 10000


def truncate_result(result: str, max_length: int | None = None) -> tuple[str, bool, str | None]:
    """截断工具执行结果。

    Args:
        result: 原始结果
        max_length: 最大长度限制，默认使用 MAX_RESULT_LENGTH

    Returns:
        (截断后的结果, 是否被截断, 截断原因)
    """
    if max_length is None:
        max_length = MAX_RESULT_LENGTH

    if len(result) <= max_length:
        return result, False, None

    truncated = result[:max_length]
    reason = f"Result exceeded {max_length} characters, truncated from {len(result)} chars"
    return truncated, True, reason


def extract_tool_category(tool_name: str) -> str:
    """根据工具名推断分类。

    Args:
        tool_name: 工具名称

    Returns:
        工具分类：shell/file/memory/config/skill/general
    """
    tool_name_lower = tool_name.lower()

    if tool_name_lower in ("bash", "shell", "exec", "command"):
        return "shell"
    elif tool_name_lower in ("read_file", "write_file", "file", "read", "write", "edit"):
        return "file"
    elif tool_name_lower in ("memory", "note", "remember", "recall"):
        return "memory"
    elif tool_name_lower in ("config", "setting", "settings"):
        return "config"
    elif tool_name_lower in ("skill", "skills"):
        return "skill"
    else:
        return "general"


def get_tool_source(tool_name: str) -> str:
    """推断工具来源。

    Args:
        tool_name: 工具名称

    Returns:
        工具来源：builtin/custom/skill
    """
    # 这里是简化实现，实际可能需要从工具注册表获取
    return "builtin"