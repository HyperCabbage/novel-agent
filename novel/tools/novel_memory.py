from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class PlotThread(BaseModel):
    id: str
    thread_name: str
    content: str
    status: str = "active"
    related_chapters: list[str] = Field(default_factory=list)
    related_characters: list[str] = Field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


class PlotMemoryStore(BaseModel):
    threads: list[PlotThread] = Field(default_factory=list)
    foreshadows: list[dict] = Field(default_factory=list)


from agent.core.interfaces import Tool, ToolResult
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource


class NovelMemoryTool(Tool):
    def __init__(self, workspace_dir: str = ".", data_dir: str = "novel_data"):
        self.workspace_dir = Path(workspace_dir)
        self.data_dir = self.workspace_dir / data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._memory_path = self.data_dir / "plot_memory.json"
        self._md_memory_path = self.workspace_dir / "plot_memory.md"

    @property
    def name(self) -> str:
        return "novel_memory"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.NOVEL_MEMORY,
            risk_level=RiskLevel.WORKSPACE_WRITE,
            requires_approval=False,
            timeout_seconds=60,
        )

    @property
    def description(self) -> str:
        return (
            "Track plot threads and foreshadowing across the novel. Record plot events "
            "with their associated chapters and characters, recall plot threads, "
            "check foreshadowing status (planted vs. resolved), and list all active story threads. "
            "Essential for maintaining narrative consistency in long-form fiction."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["record_plot", "recall_plot", "check_foreshadow", "list_threads", "add_foreshadow", "resolve_foreshadow"],
                    "description": "The action to perform on plot memory",
                },
                "thread_name": {
                    "type": "string",
                    "description": "Name of the plot thread.",
                },
                "content": {
                    "type": "string",
                    "description": "Description of the plot event/thread.",
                },
                "related_chapters": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Chapter IDs related to this thread.",
                },
                "related_characters": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Character IDs related to this thread.",
                },
                "chapter_id": {
                    "type": "string",
                    "description": "Chapter ID for foreshadow operations.",
                },
                "foreshadow_id": {
                    "type": "string",
                    "description": "Foreshadow ID for resolve action.",
                },
                "hint": {
                    "type": "string",
                    "description": "The foreshadowing hint planted.",
                },
                "resolution": {
                    "type": "string",
                    "description": "How the foreshadowing was resolved.",
                },
            },
            "required": ["action"],
        }

    def _load_store(self) -> PlotMemoryStore:
        if self._memory_path.exists():
            data = json.loads(self._memory_path.read_text(encoding="utf-8"))
            return PlotMemoryStore(**data)
        return PlotMemoryStore()

    def _save_store(self, store: PlotMemoryStore) -> None:
        self._memory_path.write_text(store.model_dump_json(indent=2), encoding="utf-8")
        
        # 同时保存为 Markdown，方便阅读
        md_content = "# 情节记忆\n\n"
        
        # 情节线
        active_threads = [t for t in store.threads if t.status == "active"]
        resolved_threads = [t for t in store.threads if t.status == "resolved"]
        
        md_content += f"## 情节线（{len(store.threads)} 条）\n\n"
        
        if active_threads:
            md_content += f"### 进行中（{len(active_threads)}）\n\n"
            for t in active_threads:
                md_content += f"#### {t.thread_name}\n\n"
                md_content += f"{t.content}\n\n"
                if t.related_chapters:
                    md_content += f"**相关章节：** {', '.join(t.related_chapters)}\n\n"
                if t.related_characters:
                    md_content += f"**相关人物：** {', '.join(t.related_characters)}\n\n"
                md_content += "---\n\n"
        
        if resolved_threads:
            md_content += f"### 已完成（{len(resolved_threads)}）\n\n"
            for t in resolved_threads:
                md_content += f"- {t.thread_name}\n"
        
        # 伏笔
        pending_foreshadows = [f for f in store.foreshadows if not f.get("resolved")]
        resolved_foreshadows = [f for f in store.foreshadows if f.get("resolved")]
        
        md_content += f"## 伏笔（{len(store.foreshadows)} 个）\n\n"
        
        if pending_foreshadows:
            md_content += f"### 待回收（{len(pending_foreshadows)}）\n\n"
            for fs in pending_foreshadows:
                md_content += f"#### 伏笔（章节：{fs.get('chapter_id', '?')}）\n\n"
                md_content += f"{fs.get('hint', '')}\n\n"
                md_content += "---\n\n"
        
        if resolved_foreshadows:
            md_content += f"### 已回收（{len(resolved_foreshadows)}）\n\n"
            for fs in resolved_foreshadows:
                md_content += f"- {fs.get('hint', '')}\n"
                if fs.get('resolution'):
                    md_content += f"  - 回收：{fs.get('resolution', '')}\n"
                md_content += "\n"
        
        self._md_memory_path.write_text(md_content, encoding="utf-8")

    async def execute(
        self,
        action: str,
        thread_name: str | None = None,
        content: str | None = None,
        related_chapters: list[str] | None = None,
        related_characters: list[str] | None = None,
        chapter_id: str | None = None,
        foreshadow_id: str | None = None,
        hint: str | None = None,
        resolution: str | None = None,
    ) -> ToolResult:
        try:
            if action == "record_plot":
                return await self._record_plot(thread_name or "unnamed", content or "", related_chapters or [], related_characters or [])
            elif action == "recall_plot":
                return await self._recall_plot(thread_name)
            elif action == "list_threads":
                return await self._list_threads()
            elif action == "check_foreshadow":
                return await self._check_foreshadow(chapter_id)
            elif action == "add_foreshadow":
                return await self._add_foreshadow(chapter_id, hint or "")
            elif action == "resolve_foreshadow":
                return await self._resolve_foreshadow(foreshadow_id, chapter_id, resolution or "")
            else:
                return ToolResult(success=False, content="", error=f"Unknown action: {action}")
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))

    async def _record_plot(
        self, thread_name: str, content: str,
        related_chapters: list[str], related_characters: list[str],
    ) -> ToolResult:
        store = self._load_store()
        now = datetime.now().isoformat()
        thread = PlotThread(
            id=str(uuid.uuid4()),
            thread_name=thread_name,
            content=content,
            related_chapters=related_chapters,
            related_characters=related_characters,
            created_at=now,
            updated_at=now,
        )
        store.threads.append(thread)
        self._save_store(store)
        return ToolResult(
            success=True,
            content=f"Plot thread recorded: id={thread.id}, name=\"{thread_name}\", chapters={len(related_chapters)}, characters={len(related_characters)}",
        )

    async def _recall_plot(self, thread_name: str | None) -> ToolResult:
        store = self._load_store()
        if thread_name:
            name_lower = thread_name.lower()
            threads = [t for t in store.threads if name_lower in t.thread_name.lower()]
        else:
            threads = store.threads

        if not threads:
            filter_text = f" matching \"{thread_name}\"" if thread_name else ""
            return ToolResult(success=True, content=f"No plot threads found{filter_text}.")

        active = [t for t in threads if t.status == "active"]
        resolved = [t for t in threads if t.status == "resolved"]

        lines = []
        lines.append(f"Active Threads ({len(active)}):")
        for t in active:
            lines.append(
                f"  - {t.thread_name} (id={t.id})\n"
                f"    {t.content[:200]}\n"
                f"    Chapters: {', '.join(t.related_chapters) if t.related_chapters else 'none'}\n"
                f"    Characters: {', '.join(t.related_characters) if t.related_characters else 'none'}"
            )
        if resolved:
            lines.append(f"\nResolved Threads ({len(resolved)}):")
            for t in resolved:
                lines.append(f"  - {t.thread_name} (id={t.id})")

        return ToolResult(success=True, content="\n".join(lines))

    async def _list_threads(self) -> ToolResult:
        store = self._load_store()
        if not store.threads:
            return ToolResult(success=True, content="No plot threads recorded yet.")

        active = [t for t in store.threads if t.status == "active"]
        resolved = [t for t in store.threads if t.status == "resolved"]

        content = f"Plot Threads: {len(store.threads)} total ({len(active)} active, {len(resolved)} resolved)\n\n"
        for t in store.threads:
            content += (
                f"[{t.status}] {t.thread_name} (id={t.id})\n"
                f"  Chapters: {len(t.related_chapters)}, Characters: {len(t.related_characters)}\n"
            )

        if store.foreshadows:
            unresolved = [f for f in store.foreshadows if not f.get("resolved")]
            resolved_fs = [f for f in store.foreshadows if f.get("resolved")]
            content += f"\nForeshadowing: {len(store.foreshadows)} total ({len(unresolved)} pending, {len(resolved_fs)} resolved)\n"
            for fs in unresolved:
                content += f"  [PENDING] Ch.{fs.get('chapter_id', '?')}: {fs.get('hint', '')[:80]}\n"

        return ToolResult(success=True, content=content)

    async def _check_foreshadow(self, chapter_id: str | None) -> ToolResult:
        store = self._load_store()
        if not chapter_id:
            if not store.foreshadows:
                return ToolResult(success=True, content="No foreshadowing recorded yet.")
            pending = [f for f in store.foreshadows if not f.get("resolved")]
            resolved = [f for f in store.foreshadows if f.get("resolved")]
            return ToolResult(
                success=True,
                content=f"Foreshadowing Summary: {len(pending)} pending, {len(resolved)} resolved out of {len(store.foreshadows)} total.",
            )

        chapter_foreshadows = [f for f in store.foreshadows if f.get("chapter_id") == chapter_id]
        if not chapter_foreshadows:
            return ToolResult(success=True, content=f"No foreshadowing found for chapter {chapter_id}.")

        lines = []
        for fs in chapter_foreshadows:
            status_text = "RESOLVED" if fs.get("resolved") else "PENDING"
            lines.append(
                f"[{status_text}] id={fs.get('id', '?')}\n"
                f"  Hint: {fs.get('hint', '')}\n"
                f"  Resolution: {fs.get('resolution', 'not yet resolved')}"
            )
        return ToolResult(success=True, content=f"Foreshadowing in Chapter {chapter_id}:\n" + "\n".join(lines))

    async def _add_foreshadow(self, chapter_id: str | None, hint: str) -> ToolResult:
        if not chapter_id:
            return ToolResult(success=False, content="", error="chapter_id is required for add_foreshadow action")
        store = self._load_store()
        fs = {
            "id": str(uuid.uuid4()),
            "chapter_id": chapter_id,
            "hint": hint,
            "resolved": False,
            "resolution": None,
            "created_at": datetime.now().isoformat(),
        }
        store.foreshadows.append(fs)
        self._save_store(store)
        return ToolResult(
            success=True,
            content=f"Foreshadow planted: id={fs['id']}, chapter={chapter_id}",
        )

    async def _resolve_foreshadow(
        self, foreshadow_id: str | None, chapter_id: str | None, resolution: str,
    ) -> ToolResult:
        if not foreshadow_id:
            return ToolResult(success=False, content="", error="foreshadow_id is required for resolve_foreshadow action")
        store = self._load_store()
        found = False
        for fs in store.foreshadows:
            if fs.get("id") == foreshadow_id:
                fs["resolved"] = True
                fs["resolution"] = resolution
                if chapter_id:
                    fs["resolved_chapter_id"] = chapter_id
                found = True
                break
        if not found:
            return ToolResult(success=False, content="", error=f"Foreshadow not found: {foreshadow_id}")
        self._save_store(store)
        return ToolResult(success=True, content=f"Foreshadow resolved: {foreshadow_id}")
