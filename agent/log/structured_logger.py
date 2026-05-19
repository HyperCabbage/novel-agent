"""结构化日志记录实现。"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from agent.core.invocation_tracker import sanitize_arguments
from agent.core.types import Message, ToolCall
from agent.log.constants import DEFAULT_LOG_DIR
from agent.log.formatters import format_entry_block, format_run_header
from agent.log.serializers import (
    message_contains_serialized_payload,
    prepare_content,
    serialize_message,
)

_logger = logging.getLogger(__name__)


class LogLevel(str, Enum):
    """日志级别。"""

    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"

    @classmethod
    def from_string(cls, value: str) -> LogLevel:
        """从字符串解析日志级别。"""
        normalized = value.lower()
        for item in cls:
            if item.value == normalized:
                return item
        raise ValueError(f"Unknown log level: {value}")


class LogEntry:
    """单条结构化日志。"""

    def __init__(
        self,
        timestamp: float | None = None,
        level: LogLevel = LogLevel.INFO,
        category: str = "general",
        message: str = "",
        step_id: str | None = None,
        invocation_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.timestamp = timestamp or time.time()
        self.level = level
        self.category = category
        self.message = message
        self.step_id = step_id
        self.invocation_id = invocation_id
        self.metadata = metadata or {}

    @property
    def tool_call_id(self) -> str | None:
        """兼容旧字段名。"""
        return self.invocation_id

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "timestamp": self.timestamp,
            "level": self.level.value,
            "category": self.category,
            "message": self.message,
            "step_id": self.step_id,
            "invocation_id": self.invocation_id,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LogEntry:
        """从字典恢复日志条目。"""
        payload = data.copy()
        if "level" in payload and isinstance(payload["level"], str):
            try:
                payload["level"] = LogLevel.from_string(payload["level"])
            except ValueError:
                payload["level"] = LogLevel.INFO
        if "invocation_id" not in payload and "tool_call_id" in payload:
            payload["invocation_id"] = payload.pop("tool_call_id")
        return cls(**payload)


class LLMCallSummary:
    """LLM 调用摘要。"""

    def __init__(
        self,
        request_id: str | None = None,
        timestamp: float | None = None,
        model: str = "",
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        duration_ms: float | None = None,
        success: bool = True,
        error: str | None = None,
        tool_calls_count: int = 0,
        system_prompt_hash: str | None = None,
        last_user_message_preview: str | None = None,
        response_preview: str | None = None,
    ) -> None:
        self.request_id = request_id or f"req_{uuid.uuid4().hex[:12]}"
        self.timestamp = timestamp or time.time()
        self.model = model
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.duration_ms = duration_ms
        self.success = success
        self.error = error
        self.tool_calls_count = tool_calls_count
        self.system_prompt_hash = system_prompt_hash
        self.last_user_message_preview = last_user_message_preview
        self.response_preview = response_preview

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "request_id": self.request_id,
            "timestamp": self.timestamp,
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "duration_ms": self.duration_ms,
            "success": self.success,
            "error": self.error,
            "tool_calls_count": self.tool_calls_count,
            "system_prompt_hash": self.system_prompt_hash,
            "last_user_message_preview": self.last_user_message_preview,
            "response_preview": self.response_preview,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LLMCallSummary:
        """从字典恢复对象。"""
        return cls(**data)


class StructuredLogger:
    """结构化日志记录器。"""

    def __init__(
        self,
        log_dir: str | Path | None = None,
        *,
        redact_secrets: bool = True,
        max_text_chars: int = 2000,
        full_content: bool = False,
    ) -> None:
        self.log_dir = Path(log_dir).expanduser() if log_dir else DEFAULT_LOG_DIR
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.redact_secrets = redact_secrets
        self.max_text_chars = max_text_chars
        self.full_content = full_content
        self.current_run_id: str | None = None
        self.log_file: Path | None = None
        self.log_index = 0
        self.structured_entries: list[LogEntry] = []
        self._lock = threading.Lock()

    def start_run(self, session_id: str | None = None) -> str:
        """开始新的运行。"""
        del session_id
        self.current_run_id = f"run_{uuid.uuid4().hex[:12]}"
        self.log_index = 0
        self.structured_entries = []
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_file = self.log_dir / f"agent_run_{timestamp}.log"

        try:
            self.log_file.write_text(
                format_run_header(started_at=datetime.now(), run_id=self.current_run_id),
                encoding="utf-8",
            )
        except OSError as exc:
            _logger.warning("Failed to create log file: %s", exc)

        self._write_manifest(status="running")
        return self.current_run_id

    def start_new_run(self) -> str:
        """兼容旧方法名。"""
        return self.start_run()

    def get_log_file_path(self) -> Path | None:
        """返回当前日志文件路径。"""
        return self.log_file

    def write_entry(self, entry: LogEntry) -> None:
        """写入单条日志。"""
        if self.current_run_id is None or self.log_file is None:
            return

        with self._lock:
            self.log_index += 1
            self.structured_entries.append(entry)

            metadata_json = None
            if entry.metadata and not message_contains_serialized_payload(entry.message):
                metadata_json = json.dumps(entry.metadata, indent=2, ensure_ascii=False)

            try:
                with self.log_file.open("a", encoding="utf-8") as handle:
                    handle.write(
                        format_entry_block(
                            entry=entry,
                            index=self.log_index,
                            metadata_json=metadata_json,
                        )
                    )
            except OSError as exc:
                _logger.warning("Failed to write log entry: %s", exc)

    def write_json_log(self) -> Path:
        """导出 JSON 日志。"""
        if self.current_run_id is None:
            raise RuntimeError("No active run, call start_run() first")

        output_path = self.log_dir / f"{self.current_run_id}.structured.json"
        payload = {
            "run_id": self.current_run_id,
            "export_time": time.time(),
            "entries": [entry.to_dict() for entry in self.structured_entries],
        }
        output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return output_path

    def write_run_summary(self) -> Path:
        """写入运行摘要。"""
        return self.write_json_log()

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "run_id": self.current_run_id,
            "log_dir": str(self.log_dir),
            "log_index": self.log_index,
            "entries": [entry.to_dict() for entry in self.structured_entries],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StructuredLogger:
        """从字典恢复日志器。"""
        logger = cls(log_dir=data.get("log_dir"))
        logger.current_run_id = data.get("run_id")
        logger.log_index = data.get("log_index", 0)
        logger.structured_entries = [LogEntry.from_dict(item) for item in data.get("entries", [])]
        return logger

    def log_request(
        self,
        messages: list[Message],
        tools: list[Any] | None = None,
        *,
        step_id: str | None = None,
    ) -> None:
        """记录 LLM 请求。"""
        payload = {
            "messages": [
                serialize_message(
                    message,
                    redact_secrets=self.redact_secrets,
                    full_content=self.full_content,
                    max_text_chars=self.max_text_chars,
                )
                for message in messages
            ],
            "tools": [tool.name for tool in tools] if tools else [],
        }
        self.write_entry(
            LogEntry(
                level=LogLevel.INFO,
                category="llm_request",
                message="LLM Request:\n\n" + json.dumps(payload, indent=2, ensure_ascii=False),
                step_id=step_id,
                metadata=payload,
            )
        )

    def log_response(
        self,
        content: str,
        thinking: str | None = None,
        tool_calls: list[ToolCall] | None = None,
        finish_reason: str | None = None,
        *,
        step_id: str | None = None,
    ) -> None:
        """记录 LLM 响应。"""
        payload: dict[str, Any] = {
            "content": prepare_content(
                content,
                full_content=self.full_content,
                max_text_chars=self.max_text_chars,
            )
        }
        if thinking:
            payload["thinking"] = prepare_content(
                thinking,
                full_content=self.full_content,
                max_text_chars=self.max_text_chars,
            )
        if tool_calls:
            payload["tool_calls"] = [item.model_dump() for item in tool_calls]
        if finish_reason:
            payload["finish_reason"] = finish_reason

        self.write_entry(
            LogEntry(
                level=LogLevel.INFO,
                category="llm_response",
                message="LLM Response:\n\n" + json.dumps(payload, indent=2, ensure_ascii=False),
                step_id=step_id,
                metadata=payload,
            )
        )

    def log_tool_result(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        result_success: bool,
        result_content: str | None = None,
        result_error: str | None = None,
        *,
        step_id: str | None = None,
        invocation_id: str | None = None,
    ) -> None:
        """记录工具执行结果。"""
        sanitized_arguments, _ = sanitize_arguments(arguments)
        payload: dict[str, Any] = {
            "tool_name": tool_name,
            "arguments": sanitized_arguments,
            "success": result_success,
        }
        if result_success:
            payload["result"] = prepare_content(
                result_content or "",
                full_content=self.full_content,
                max_text_chars=self.max_text_chars,
            )
        else:
            payload["error"] = prepare_content(
                result_error or "",
                full_content=self.full_content,
                max_text_chars=self.max_text_chars,
            )

        self.write_entry(
            LogEntry(
                level=LogLevel.INFO if result_success else LogLevel.ERROR,
                category="tool_execution",
                message="Tool Execution:\n\n" + json.dumps(payload, indent=2, ensure_ascii=False),
                step_id=step_id,
                invocation_id=invocation_id,
                metadata=payload,
            )
        )

    def log_tool_execution(
        self,
        tool_name: str,
        tool_call_id: str | None = None,
        success: bool = True,
        duration_ms: float = 0.0,
        step_id: str | None = None,
        error: str | None = None,
        *,
        invocation_id: str | None = None,
    ) -> None:
        """记录工具执行摘要。"""
        self.write_entry(
            LogEntry(
                level=LogLevel.INFO if success else LogLevel.ERROR,
                category="tool_execution",
                message=f"Tool '{tool_name}' {'succeeded' if success else 'failed'} in {duration_ms:.2f}ms",
                step_id=step_id,
                invocation_id=invocation_id or tool_call_id,
                metadata={
                    "tool_name": tool_name,
                    "success": success,
                    "duration_ms": duration_ms,
                    "error": error,
                },
            )
        )

    def log_llm_call(self, summary: LLMCallSummary) -> None:
        """记录 LLM 调用摘要。"""
        self.write_entry(
            LogEntry(
                level=LogLevel.INFO if summary.success else LogLevel.ERROR,
                category="llm_call",
                message=f"LLM call to {summary.model} completed",
                metadata=summary.to_dict(),
            )
        )

    def finalize_run(self) -> None:
        """结束当前运行。"""
        if self.current_run_id is None:
            return
        self._write_manifest(status="completed", entry_count=self.log_index)

    def _write_manifest(self, *, status: str, entry_count: int | None = None) -> None:
        """写入运行清单。"""
        if self.current_run_id is None:
            return
        manifest_path = self.log_dir / f"{self.current_run_id}.manifest.json"
        payload: dict[str, Any] = {
            "run_id": self.current_run_id,
            "timestamp": time.time(),
            "log_file": str(self.log_file) if self.log_file else None,
            "status": status,
        }
        if entry_count is not None:
            payload["entry_count"] = entry_count

        try:
            manifest_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            _logger.warning("Failed to write manifest file: %s", exc)
