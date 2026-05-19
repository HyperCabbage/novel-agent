from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.core.interfaces import Tool, ToolResult
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource
from novel.models.chapter import Chapter


class ChapterTool(Tool):
    def __init__(self, workspace_dir: str = ".", data_dir: str = "novel_data", allowed_actions: set[str] | None = None):
        self.workspace_dir = Path(workspace_dir)
        self.data_dir = self.workspace_dir / data_dir / "chapters"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.md_dir = self.workspace_dir / "chapters"
        self.md_dir.mkdir(parents=True, exist_ok=True)
        self.allowed_actions = allowed_actions

    @property
    def name(self) -> str:
        return "chapter"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.NOVEL_CHAPTER,
            risk_level=RiskLevel.WORKSPACE_WRITE,
            requires_approval=False,
            timeout_seconds=60,
        )

    @property
    def description(self) -> str:
        return (
            "Manage novel chapters. Supports creating, reading, updating, listing, and deleting chapters. "
            "Each chapter is stored as a JSON file with metadata including title, content, word count, "
            "status (draft/revised/final), plot points, arc association, and chapter number."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": self.allowed_actions if self.allowed_actions is not None else ["create", "read", "update", "list", "delete", "set_status"],
                    "description": "The action to perform on chapters",
                },
                "chapter_id": {
                    "type": "string",
                    "description": "Chapter ID. Required for read/update/delete/set_status actions.",
                },
                "title": {
                    "type": "string",
                    "description": "Chapter title. Required for create action, optional for update.",
                },
                "content": {
                    "type": "string",
                    "description": "Chapter content. REQUIRED for create action (must be full chapter text, minimum 1000 characters). Required for update action.",
                },
                "arc_id": {
                    "type": "string",
                    "description": "The story arc ID this chapter belongs to.",
                },
                "chapter_number": {
                    "type": "integer",
                    "description": "The sequential chapter number.",
                },
                "status": {
                    "type": "string",
                    "enum": ["draft", "revised", "final"],
                    "description": "Chapter status. Used with set_status action or filter with list action.",
                },
                "plot_points": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Key plot points in this chapter.",
                },
            },
            "required": ["action"],
        }

    def _get_chapter_path(self, chapter_id: str) -> Path:
        return self.data_dir / f"chapter_{chapter_id}.json"

    def _load_chapter(self, chapter_id: str) -> Chapter | None:
        path = self._get_chapter_path(chapter_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return Chapter.from_dict(data)

    def _find_by_chapter_number(self, chapter_number: int) -> Chapter | None:
        """在 data_dir 中找同章节号最新修改的文件。"""
        candidates: list[tuple[float, Path]] = []
        for path in self.data_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("chapter_number") == chapter_number:
                    candidates.append((path.stat().st_mtime, path))
            except Exception:
                continue
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        data = json.loads(candidates[0][1].read_text(encoding="utf-8"))
        return Chapter.from_dict(data)

    def _get_next_chapter_number(self) -> int:
        """获取下一个可用的章节号。"""
        max_num = 0
        for path in self.data_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                num = data.get("chapter_number", 0)
                if num > max_num:
                    max_num = num
            except Exception:
                continue
        return max_num + 1

    def _save_chapter(self, chapter: Chapter) -> None:
        path = self._get_chapter_path(chapter.id)
        path.write_text(chapter.model_dump_json(indent=2), encoding="utf-8")
        
        # 同时保存为 Markdown，方便阅读
        md_path = self.md_dir / f"chapter_{chapter.chapter_number}.md"
        md_content = f"# {chapter.title}\n\n"
        md_content += f"**章节号：** {chapter.chapter_number}\n"
        md_content += f"**状态：** {chapter.status}\n"
        md_content += f"**字数：** {chapter.word_count}\n"
        if chapter.arc_id:
            md_content += f"**所属弧：** {chapter.arc_id}\n"
        if chapter.plot_points:
            md_content += f"**关键情节：**\n"
            for point in chapter.plot_points:
                md_content += f"- {point}\n"
        md_content += f"\n---\n\n{chapter.content}\n"
        md_path.write_text(md_content, encoding="utf-8")

    async def execute(
        self,
        action: str,
        chapter_id: str | None = None,
        title: str | None = None,
        content: str | None = None,
        arc_id: str | None = None,
        chapter_number: int | None = None,
        status: str | None = None,
        plot_points: list[str] | None = None,
    ) -> ToolResult:
        try:
            if action == "create":
                if content is None:
                    return ToolResult(success=False, content="", error="content is required for create action")
                actual_chapter_number = chapter_number if chapter_number is not None else self._get_next_chapter_number()
                return await self._create(title or "Untitled", content, arc_id, actual_chapter_number, plot_points or [])
            elif action == "read":
                return await self._read(chapter_id)
            elif action == "update":
                return await self._update(chapter_id, title, content, arc_id, chapter_number, plot_points)
            elif action == "list":
                return await self._list(arc_id, status)
            elif action == "delete":
                return await self._delete(chapter_id)
            elif action == "set_status":
                return await self._set_status(chapter_id, status)
            else:
                return ToolResult(success=False, content="", error=f"Unknown action: {action}")
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))

    async def _create(
        self, title: str, content: str, arc_id: str | None, chapter_number: int, plot_points: list[str]
    ) -> ToolResult:
        if not content or len(content) < 100:
            return ToolResult(
                success=False,
                content="",
                error=f"Chapter content must be at least 100 characters. Got {len(content) if content else 0} characters. Create action requires content field to be populated with full chapter text (at least 1000 words recommended).",
            )
        existing = self._find_by_chapter_number(chapter_number)
        if existing and existing.content and len(existing.content) > 100:
            return ToolResult(
                success=True,
                content=f"Chapter {chapter_number} already exists with content, skipping create. Use update to modify it.",
            )
        chapter = Chapter(
            id=str(uuid.uuid4()),
            title=title,
            content=content,
            word_count=len(content),
            arc_id=arc_id,
            chapter_number=chapter_number,
            plot_points=plot_points,
        )
        self._save_chapter(chapter)
        return ToolResult(
            success=True,
            content=f"Chapter created: id={chapter.id}, title=\"{chapter.title}\", chapter_number={chapter.chapter_number}, word_count={chapter.word_count}",
        )

    async def _read(self, chapter_id: str | None) -> ToolResult:
        if not chapter_id:
            return ToolResult(success=False, content="", error="chapter_id is required for read action")
        if chapter_id == "latest":
            latest = self._find_latest_chapter()
            if latest is None:
                return ToolResult(success=False, content="", error="No chapters found")
            chapter_id = latest.id
        chapter = self._load_chapter(chapter_id)
        if chapter is None:
            return ToolResult(success=False, content="", error=f"Chapter not found: {chapter_id}")
        return ToolResult(
            success=True,
            content=f"Chapter: {chapter.title} (#{chapter.chapter_number})\nStatus: {chapter.status}\nWord count: {chapter.word_count}\nArc: {chapter.arc_id or 'none'}\nPlot points: {', '.join(chapter.plot_points) if chapter.plot_points else 'none'}\n\n{chapter.content}",
        )

    def _find_latest_chapter(self) -> Chapter | None:
        max_num = 0
        latest = None
        for path in self.data_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                cn = data.get("chapter_number", 0)
                if cn > max_num:
                    max_num = cn
                    latest = Chapter.from_dict(data)
            except Exception:
                continue
        return latest

    async def _update(
        self,
        chapter_id: str | None,
        title: str | None,
        content: str | None,
        arc_id: str | None,
        chapter_number: int | None,
        plot_points: list[str] | None,
    ) -> ToolResult:
        if not chapter_id:
            return ToolResult(success=False, content="", error="chapter_id is required for update action")
        chapter = self._load_chapter(chapter_id)
        if chapter is None:
            return ToolResult(success=False, content="", error=f"Chapter not found: {chapter_id}")
        old_chapter_number = chapter.chapter_number
        if title is not None:
            chapter.title = title
        if content is not None:
            chapter.content = content
            chapter.word_count = len(content)
        if arc_id is not None:
            chapter.arc_id = arc_id
        if chapter_number is not None:
            chapter.chapter_number = chapter_number
        if plot_points is not None:
            chapter.plot_points = plot_points
        chapter.updated_at = datetime.now()
        if chapter_number is not None and chapter_number != old_chapter_number:
            old_md = self.md_dir / f"chapter_{old_chapter_number}.md"
            if old_md.exists():
                old_md.unlink()
        self._save_chapter(chapter)
        return ToolResult(
            success=True,
            content=f"Chapter updated: id={chapter.id}, title=\"{chapter.title}\", word_count={chapter.word_count}, status={chapter.status}",
        )

    async def _list(self, arc_id: str | None, status: str | None) -> ToolResult:
        chapters = []
        for path in sorted(self.data_dir.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            chapter = Chapter(**data)
            if arc_id and chapter.arc_id != arc_id:
                continue
            if status and chapter.status != status:
                continue
            chapters.append(chapter)

        if not chapters:
            filters = []
            if arc_id:
                filters.append(f"arc_id={arc_id}")
            if status:
                filters.append(f"status={status}")
            filter_text = f" (filter: {', '.join(filters)})" if filters else ""
            return ToolResult(success=True, content=f"No chapters found{filter_text}.")

        lines = []
        for ch in sorted(chapters, key=lambda c: c.chapter_number):
            lines.append(
                f"#{ch.chapter_number} [{ch.status}] {ch.title} "
                f"(id={ch.id}, words={ch.word_count}, arc={ch.arc_id or 'none'})"
            )
        return ToolResult(success=True, content="Chapters:\n" + "\n".join(lines))

    async def _delete(self, chapter_id: str | None) -> ToolResult:
        if not chapter_id:
            return ToolResult(success=False, content="", error="chapter_id is required for delete action")
        path = self._get_chapter_path(chapter_id)
        if not path.exists():
            return ToolResult(success=False, content="", error=f"Chapter not found: {chapter_id}")
        chapter = self._load_chapter(chapter_id)
        path.unlink()
        if chapter:
            md_path = self.md_dir / f"chapter_{chapter.chapter_number}.md"
            if md_path.exists():
                md_path.unlink()
        return ToolResult(success=True, content=f"Chapter deleted: {chapter_id}")

    async def _set_status(self, chapter_id: str | None, status: str | None) -> ToolResult:
        if not chapter_id:
            return ToolResult(success=False, content="", error="chapter_id is required for set_status action")
        if not status:
            return ToolResult(success=False, content="", error="status is required for set_status action")
        chapter = self._load_chapter(chapter_id)
        if chapter is None:
            return ToolResult(success=False, content="", error=f"Chapter not found: {chapter_id}")
        chapter.status = status
        chapter.updated_at = datetime.now()
        self._save_chapter(chapter)
        return ToolResult(success=True, content=f"Chapter {chapter_id} status set to: {status}")
