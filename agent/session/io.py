"""会话存储 IO 工具。

提供原子写入模式（temp file + replace）的公共实现，
避免 SessionStore、SessionIndex 等类重复实现相同的写入逻辑。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path


def atomic_write_json(
    data: dict | list,
    target_path: Path,
    base_dir: Path,
    error_class: type[Exception],
    error_message: str,
) -> None:
    """原子写入 JSON 文件（temp file + replace）。

    Args:
        data: 要写入的 JSON 数据
        target_path: 目标文件路径
        base_dir: 基础目录（用于创建临时文件）
        error_class: 异常类
        error_message: 错误消息模板

    Raises:
        error_class: 当写入失败时抛出
    """
    temp_path: Path | None = None
    try:
        # 序列化为 JSON
        payload = json.dumps(data, indent=2, ensure_ascii=False)

        # 写入临时文件
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            delete=False,
            dir=base_dir,
            suffix=".tmp",
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)

        if temp_path is None:
            raise error_class(error_message.format(target=target_path))

        # 原子替换
        temp_path.replace(target_path)
    except OSError as exc:
        raise error_class(error_message.format(target=target_path)) from exc
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink(missing_ok=True)


def load_json_safe(path: Path, error_class: type[Exception], error_message: str) -> dict | list:
    """安全加载 JSON 文件。

    Args:
        path: 文件路径
        error_class: 异常类
        error_message: 错误消息模板

    Returns:
        JSON 数据

    Raises:
        error_class: 当文件不存在或损坏时抛出
    """
    if not path.exists():
        raise error_class(error_message.format(path=path))

    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise error_class(error_message.format(path=path)) from exc
