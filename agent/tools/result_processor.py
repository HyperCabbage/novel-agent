"""工具结果处理器。"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from agent.policy.config import ToolResultConfig

from .result import StructuredToolResult, ToolResultMetadata


def estimate_tokens(text: str, chars_per_token: float = 4.0) -> int:
    """估算文本的 token 数量。

    Args:
        text: 文本内容
        chars_per_token: 每个 token 平均字符数

    Returns:
        估算的 token 数
    """
    return int(len(text) / chars_per_token)


def truncate_to_tokens(text: str, max_tokens: int, chars_per_token: float = 4.0) -> str:
    """按 token 数截断文本。

    Args:
        text: 文本内容
        max_tokens: 最大 token 数
        chars_per_token: 每个 token 平均字符数

    Returns:
        截断后的文本
    """
    max_chars = max_tokens * chars_per_token
    if len(text) <= max_chars:
        return text
    return text[:int(max_chars)]


async def process_large_result(
    result: StructuredToolResult,
    config: ToolResultConfig,
    summary_fn: Callable[[str, int], Awaitable[str]] | None = None,
) -> StructuredToolResult:
    """处理可能过大的工具结果。

    Args:
        result: 工具结果
        config: 结果处理配置
        summary_fn: 摘要生成函数，签名 (content, max_tokens) -> str

    Returns:
        处理后的结果
    """
    content = result.content or ""

    # 检查是否超过阈值
    if len(content) < config.large_result_threshold:
        return result

    # 估算 token 数
    token_count = estimate_tokens(content)

    if token_count <= config.max_tokens:
        # 没有超过限制，但超过阈值，生成预览
        if result.metadata:
            result.metadata.truncated_reason = f"Output size: {len(content)} bytes"
        return result

    # 超过限制，需要截断
    truncated_content = truncate_to_tokens(content, config.max_tokens)

    # 生成摘要
    summary = None
    if config.truncate_with_summary and summary_fn:
        try:
            summary = await summary_fn(content, config.summary_max_tokens)
        except Exception:
            summary = None

    # 保存完整内容到文件
    saved_path = None
    if config.store_large_results:
        saved_path = _save_to_file(content, config.large_result_dir, result)

    # 构建截断后的结果
    display_content = f"[truncated output: exceeded {config.max_tokens} tokens]\n{truncated_content}"
    if summary:
        display_content = f"[摘要]\n{summary}\n\n[截断内容]\n{truncated_content}"

    if saved_path:
        display_content += f"\n\n[完整输出已保存至: {saved_path}]"

    result.content = display_content
    result.is_truncated = True
    result.truncated_reason = f"Output exceeded {config.max_tokens} tokens"
    if result.metadata:
        result.metadata.truncated_reason = result.truncated_reason

    if saved_path:
        result.artifacts.append(saved_path)

    # model_content 包含截断的内容
    result.model_content = display_content

    return result


def _save_to_file(
    content: str,
    output_dir: str,
    result: StructuredToolResult,
) -> str | None:
    """保存内容到文件。

    Args:
        content: 内容
        output_dir: 输出目录
        result: 结果对象，用于提取文件名

    Returns:
        保存的文件路径
    """
    try:
        # 确保目录存在
        path = Path(output_dir)
        path.mkdir(parents=True, exist_ok=True)

        # 生成文件名
        timestamp = int(time.time() * 1000)
        tool_name = result.metadata.tool_category.value if result.metadata and result.metadata.tool_category else "unknown"
        filename = f"result_{tool_name}_{timestamp}.txt"
        filepath = path / filename

        # 保存内容
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)

        return str(filepath)
    except Exception:
        return None


def process_result(
    success: bool,
    content: str,
    error: str | None = None,
    duration_ms: int = 0,
    metadata: ToolResultMetadata | None = None,
) -> StructuredToolResult:
    """创建标准化的工具结果。

    Args:
        success: 是否成功
        content: 内容
        error: 错误信息
        duration_ms: 执行耗时
        metadata: 元数据

    Returns:
        结构化结果
    """
    if metadata is None:
        metadata = ToolResultMetadata()

    metadata.duration_ms = duration_ms

    return StructuredToolResult(
        success=success,
        content=content,
        error=error,
        metadata=metadata,
    )
