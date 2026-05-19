"""记忆持久化能力。"""

from __future__ import annotations

import json
import tempfile
import threading
from json import JSONDecodeError
from pathlib import Path

from agent.config.defaults import DEFAULT_MEMORY_FILENAME, DEFAULT_WORKSPACE_DIR
from agent.memory.models import MemoryNote


class MemoryStoreError(Exception):
    """当记忆存储无法安全读写持久化数据时抛出。"""


def get_default_memory_file(workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR) -> Path:
    """返回工作空间对应的默认记忆文件。"""
    return Path(workspace_dir) / DEFAULT_MEMORY_FILENAME


class JsonMemoryStore:
    """基于 JSON 文件的轻量记忆存储。"""

    def __init__(self, memory_file: str | Path | None = None):
        self.memory_file = Path(memory_file) if memory_file else get_default_memory_file()
        self._write_lock = threading.Lock()

    def list_notes(self, category: str | None = None, limit: int | None = None) -> list[MemoryNote]:
        """读取记忆。"""
        notes = self._load_notes()
        if category:
            notes = [note for note in notes if note.category == category]
        notes = [
            note
            for _, note in sorted(
                enumerate(notes),
                key=lambda item: (item[1].timestamp, item[0]),
                reverse=True,
            )
        ]
        if limit is not None:
            notes = notes[:limit]
        return notes

    def add_note(self, content: str, category: str = "general") -> MemoryNote:
        """追加一条记忆并写回文件。"""
        with self._write_lock:
            notes = self._load_notes()
            note = MemoryNote(category=category, content=content)
            notes.append(note)
            self._save_notes(notes)
            return note

    def _load_notes(self) -> list[MemoryNote]:
        """读取文件。"""
        if not self.memory_file.exists():
            return []

        try:
            raw_notes = json.loads(self.memory_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, JSONDecodeError) as exc:
            raise MemoryStoreError(f"Memory file is unreadable or corrupted: {self.memory_file}") from exc

        if not isinstance(raw_notes, list):
            raise MemoryStoreError(f"Memory file must contain a JSON list: {self.memory_file}")

        return [MemoryNote(**note) for note in raw_notes]

    def _save_notes(self, notes: list[MemoryNote]) -> None:
        """以原子替换方式保存记忆。"""
        self.memory_file.parent.mkdir(parents=True, exist_ok=True)
        payload = [note.model_dump(mode="json") for note in notes]

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                delete=False,
                dir=self.memory_file.parent,
                suffix=".tmp",
            ) as handle:
                temp_path = Path(handle.name)
                json.dump(payload, handle, indent=2, ensure_ascii=False)
            if temp_path is None:
                raise MemoryStoreError("Temporary memory file was not created")
            temp_path.replace(self.memory_file)
        except OSError as exc:
            raise MemoryStoreError(f"Failed to persist memory file: {self.memory_file}") from exc
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink(missing_ok=True)
