from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from agent.core.interfaces import Tool, ToolResult
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource
from novel.models.chapter import Chapter
from novel.models.world import WorldSetting


class WorldBuildingTool(Tool):
    def __init__(self, workspace_dir: str = ".", data_dir: str = "novel_data"):
        self.workspace_dir = Path(workspace_dir)
        self.data_dir = self.workspace_dir / data_dir / "world_settings"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._chapters_dir = self.workspace_dir / data_dir / "chapters"
        self._md_world_path = self.workspace_dir / "world_building.md"

    @property
    def name(self) -> str:
        return "world_building"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.NOVEL_WORLD,
            risk_level=RiskLevel.WORKSPACE_WRITE,
            requires_approval=False,
            timeout_seconds=60,
        )

    @property
    def description(self) -> str:
        return (
            "Manage world-building settings. Add, query, update, and categorize world elements "
            "such as locations, magic systems, history, cultures, and politics. "
            "Supports consistency checking against existing chapters to ensure settings "
            "remain coherent throughout the story."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add_setting", "query", "list_category", "update", "consistency_check", "delete"],
                    "description": "The action to perform on world settings",
                },
                "setting_id": {
                    "type": "string",
                    "description": "Setting ID. Required for update/delete actions.",
                },
                "category": {
                    "type": "string",
                    "description": "Setting category (e.g., location, magic_system, history, culture, politics, technology, religion).",
                },
                "name": {
                    "type": "string",
                    "description": "Setting name.",
                },
                "content": {
                    "type": "string",
                    "description": "Detailed setting content.",
                },
                "related_characters": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Character IDs related to this setting.",
                },
                "related_locations": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Location IDs related to this setting.",
                },
                "first_introduced_in": {
                    "type": "string",
                    "description": "Chapter ID where this setting is first introduced.",
                },
            },
            "required": ["action"],
        }

    def _get_setting_path(self, setting_id: str) -> Path:
        return self.data_dir / f"world_{setting_id}.json"

    def _get_setting_path_by_name(self, setting: WorldSetting) -> Path:
        safe_cat = "".join(c if c not in r'\<>:"/\|?*' else "_" for c in setting.category)
        safe_name = "".join(c if c not in r'\<>:"/\|?*' else "_" for c in setting.name)
        return self.data_dir / f"world_{safe_cat}_{safe_name}.json"

    def _load_setting(self, setting_id: str) -> WorldSetting | None:
        path = self._get_setting_path(setting_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return WorldSetting(**data)

    def _save_setting(self, setting: WorldSetting) -> None:
        path = self._get_setting_path(setting.id)
        path.write_text(setting.model_dump_json(indent=2), encoding="utf-8")
        name_path = self._get_setting_path_by_name(setting)
        name_path.write_text(setting.model_dump_json(indent=2), encoding="utf-8")
        self._update_world_markdown()
    
    def _update_world_markdown(self) -> None:
        # 每次保存时重写整个 world_building.md
        settings = self._load_all_settings()
        md_content = "# 世界观设定\n\n"
        
        # 按分类分组
        categories: dict[str, list[WorldSetting]] = {}
        for ws in settings:
            if ws.category not in categories:
                categories[ws.category] = []
            categories[ws.category].append(ws)
        
        # 逐个分类写入
        for category, items in sorted(categories.items()):
            md_content += f"## {category}\n\n"
            for ws in items:
                md_content += f"### {ws.name}\n\n"
                md_content += f"{ws.content}\n\n"
                if ws.related_characters:
                    md_content += f"**相关人物：** {', '.join(ws.related_characters)}\n\n"
                if ws.related_locations:
                    md_content += f"**相关地点：** {', '.join(ws.related_locations)}\n\n"
                if ws.first_introduced_in:
                    md_content += f"**首次出现章节：** {ws.first_introduced_in}\n\n"
                md_content += "---\n\n"
        
        self._md_world_path.write_text(md_content, encoding="utf-8")

    def _load_all_settings(self) -> list[WorldSetting]:
        seen: set[str] = set()
        settings = []
        if self.data_dir.exists():
            for path in self.data_dir.glob("*.json"):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    ws = WorldSetting(**data)
                    if ws.id not in seen:
                        seen.add(ws.id)
                        settings.append(ws)
                except Exception:
                    continue
        return settings

    def _load_all_chapters(self) -> list[Chapter]:
        chapters = []
        if self._chapters_dir.exists():
            for path in sorted(self._chapters_dir.glob("*.json")):
                data = json.loads(path.read_text(encoding="utf-8"))
                chapters.append(Chapter.from_dict(data))
        return chapters

    async def execute(
        self,
        action: str,
        setting_id: str | None = None,
        category: str | None = None,
        name: str | None = None,
        content: str | None = None,
        related_characters: list[str] | None = None,
        related_locations: list[str] | None = None,
        first_introduced_in: str | None = None,
    ) -> ToolResult:
        try:
            if action == "add_setting":
                return await self._add_setting(
                    category or "general", name or "Unnamed", content or "",
                    related_characters or [], related_locations or [], first_introduced_in,
                )
            elif action == "query":
                return await self._query(name)
            elif action == "list_category":
                return await self._list_category(category or "general")
            elif action == "update":
                return await self._update(setting_id, content, related_characters, related_locations)
            elif action == "consistency_check":
                return await self._consistency_check(setting_id)
            elif action == "delete":
                return await self._delete(setting_id)
            else:
                return ToolResult(success=False, content="", error=f"Unknown action: {action}")
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))

    async def _add_setting(
        self, category: str, name: str, content: str,
        related_characters: list[str], related_locations: list[str],
        first_introduced_in: str | None,
    ) -> ToolResult:
        # 检查是否已存在同名设定
        existing = self._load_all_settings()
        for ws in existing:
            if ws.category == category and ws.name == name:
                return ToolResult(
                    success=True,
                    content=f"World setting already exists: [{category}] {name} (id={ws.id}). Use update to modify it.",
                )
        setting = WorldSetting(
            id=str(uuid.uuid4()),
            category=category,
            name=name,
            content=content,
            related_characters=related_characters,
            related_locations=related_locations,
            first_introduced_in=first_introduced_in,
        )
        self._save_setting(setting)
        return ToolResult(
            success=True,
            content=f"World setting added: id={setting.id}, name=\"{setting.name}\", category={setting.category}",
        )

    async def _query(self, name: str | None) -> ToolResult:
        settings = self._load_all_settings()
        if name:
            name_lower = name.lower()
            settings = [s for s in settings if name_lower in s.name.lower() or name_lower in s.content.lower()]

        if not settings:
            return ToolResult(success=True, content=f"No world settings found matching: {name or 'all'}")

        lines = []
        for ws in sorted(settings, key=lambda s: (s.category, s.name)):
            lines.append(
                f"[{ws.category}] {ws.name} (id={ws.id})\n"
                f"  Content: {ws.content[:200]}...\n"
            )
        return ToolResult(success=True, content="World Settings:\n" + "\n".join(lines))

    async def _list_category(self, category: str) -> ToolResult:
        all_settings = self._load_all_settings()
        filtered = [s for s in all_settings if s.category == category]

        if not filtered:
            return ToolResult(success=True, content=f"No settings found in category: {category}")

        lines = []
        for ws in sorted(filtered, key=lambda s: s.name):
            lines.append(
                f"{ws.name} (id={ws.id})\n"
                f"  Characters: {', '.join(ws.related_characters) if ws.related_characters else 'none'}\n"
                f"  Locations: {', '.join(ws.related_locations) if ws.related_locations else 'none'}\n"
                f"  Content: {ws.content[:150]}..."
            )
        return ToolResult(
            success=True,
            content=f"World Settings [{category}] ({len(filtered)} found):\n" + "\n".join(lines),
        )

    async def _update(
        self, setting_id: str | None, content: str | None,
        related_characters: list[str] | None, related_locations: list[str] | None,
    ) -> ToolResult:
        if not setting_id:
            return ToolResult(success=False, content="", error="setting_id is required for update action")
        setting = self._load_setting(setting_id)
        if setting is None:
            return ToolResult(success=False, content="", error=f"Setting not found: {setting_id}")
        if content is not None:
            setting.content = content
        if related_characters is not None:
            setting.related_characters = related_characters
        if related_locations is not None:
            setting.related_locations = related_locations
        self._save_setting(setting)
        return ToolResult(success=True, content=f"Setting updated: {setting_id}")

    async def _consistency_check(self, setting_id: str | None) -> ToolResult:
        if setting_id:
            setting = self._load_setting(setting_id)
            if setting is None:
                return ToolResult(success=False, content="", error=f"Setting not found: {setting_id}")
            settings = [setting]
        else:
            settings = self._load_all_settings()

        chapters = self._load_all_chapters()
        if not chapters:
            return ToolResult(success=True, content="No chapters exist yet. Consistency check requires chapters to compare against.")

        issues = []
        for ws in settings:
            setting_words = set(ws.name.lower().split() + ws.content.lower().split())
            mentioned_in = []
            for ch in chapters:
                ch_lower = ch.content.lower()
                if ws.name.lower() in ch_lower or any(
                    keyword in ch_lower for keyword in ws.content.lower().split()
                    if len(keyword) > 4
                ):
                    mentioned_in.append(f"#{ch.chapter_number} {ch.title[:40]}")

            if ws.first_introduced_in and ws.first_introduced_in not in [ch.id for ch in chapters]:
                issues.append(
                    f"[ISSUE] Setting \"{ws.name}\" references chapter {ws.first_introduced_in} "
                    f"which doesn't exist yet."
                )

            if mentioned_in:
                pass
            else:
                issues.append(
                    f"[NOTE] Setting \"{ws.name}\" [{ws.category}] has not been explicitly "
                    f"referenced in any chapter content yet."
                )

        if not issues:
            return ToolResult(success=True, content="Consistency check passed. No issues found with world settings.")

        return ToolResult(success=True, content="Consistency Check Results:\n" + "\n".join(issues))

    async def _delete(self, setting_id: str | None) -> ToolResult:
        if not setting_id:
            return ToolResult(success=False, content="", error="setting_id is required for delete action")
        path = self._get_setting_path(setting_id)
        if not path.exists():
            return ToolResult(success=False, content="", error=f"Setting not found: {setting_id}")
        setting = self._load_setting(setting_id)
        path.unlink()
        if setting:
            name_path = self._get_setting_path_by_name(setting)
            if name_path.exists():
                name_path.unlink()
            self._update_world_markdown()
        return ToolResult(success=True, content=f"Setting deleted: {setting_id}")
