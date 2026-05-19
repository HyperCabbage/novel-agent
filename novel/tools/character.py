from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from agent.core.interfaces import Tool, ToolResult
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource
from novel.models.character import Character


class CharacterTool(Tool):
    def __init__(self, workspace_dir: str = ".", data_dir: str = "novel_data"):
        self.workspace_dir = Path(workspace_dir)
        self.data_dir = self.workspace_dir / data_dir / "characters"
        self.meta_dir = self.workspace_dir / data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def _get_novel_info(self) -> tuple[str, str]:
        """返回 (novel_title, novel_id)，从 novel_meta.json 或 outline.json 读取。"""
        meta_path = self.meta_dir / "novel_meta.json"
        if meta_path.exists():
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                return data.get("novel_title", ""), data.get("id", "")
            except Exception:
                pass
        outline_path = self.meta_dir / "outline.json"
        if outline_path.exists():
            try:
                data = json.loads(outline_path.read_text(encoding="utf-8"))
                return data.get("novel_title", ""), data.get("id", "")
            except Exception:
                pass
        return "", ""

    @property
    def name(self) -> str:
        return "character"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.NOVEL_CHARACTER,
            risk_level=RiskLevel.WORKSPACE_WRITE,
            requires_approval=False,
            timeout_seconds=60,
        )

    @property
    def description(self) -> str:
        return (
            "Manage character profiles and character sheet documents. "
            "Each character has a name, role (protagonist/supporting/antagonist/minor), description, "
            "backstory, traits, relationships, motivations, and arc progression tracking. "
            "A character sheet document (Markdown) can be auto-generated or manually written "
            "to preserve physical appearance, personality, hobbies, and other details for consistency. "
            "File naming convention: {作品名}_{角色名}.md"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "create", "search", "update", "list", "delete", "add_relation",
                        "read_sheet", "update_sheet", "generate_sheet", "set_novel_title",
                    ],
                    "description": "The action to perform on characters",
                },
                "character_id": {
                    "type": "string",
                    "description": "Character ID. Required for update/delete/add_relation/read_sheet/update_sheet actions.",
                },
                "name": {
                    "type": "string",
                    "description": "Character name. Required for create action, used for search.",
                },
                "role": {
                    "type": "string",
                    "enum": ["protagonist", "supporting", "antagonist", "minor"],
                    "description": "Character role. Used for create action or list filter.",
                },
                "description": {
                    "type": "string",
                    "description": "Character physical/personality description.",
                },
                "backstory": {
                    "type": "string",
                    "description": "Character backstory and history.",
                },
                "traits": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Character personality traits.",
                },
                "motivations": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Character motivations and goals.",
                },
                "target_id": {
                    "type": "string",
                    "description": "Target character ID for add_relation action.",
                },
                "relation_desc": {
                    "type": "string",
                    "description": "Description of the relationship for add_relation action.",
                },
                "novel_title": {
                    "type": "string",
                    "description": "The novel's title. Used for naming character sheet files. Required for create/generate_sheet when novel title is not yet set.",
                },
                "sheet_content": {
                    "type": "string",
                    "description": "Character sheet content in Markdown format. Used with update_sheet action.",
                },
                "auto_generate_sheet": {
                    "type": "boolean",
                    "description": "Whether to auto-generate a detailed character sheet when creating. Defaults to true.",
                },
            },
            "required": ["action"],
        }

    def _get_meta_path(self) -> Path:
        return self.meta_dir / "novel_meta.json"

    def _load_meta(self) -> dict[str, Any]:
        path = self._get_meta_path()
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return {"novel_title": None}

    def _save_meta(self, meta: dict[str, Any]) -> None:
        self._get_meta_path().write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def _get_sheet_path(self, character_name: str) -> Path:
        meta = self._load_meta()
        novel_title = meta.get("novel_title") or "未命名作品"
        safe_name = "".join(c if c not in r'\<>:"/\|?*' else "_" for c in character_name)
        safe_novel = "".join(c if c not in r'\<>:"/\|?*' else "_" for c in novel_title)
        return self.data_dir / f"{safe_novel}_{safe_name}.md"

    def _get_character_path(self, character_id: str) -> Path:
        return self.data_dir / f"{character_id}.json"

    def _get_character_path_by_name(self, name: str) -> Path:
        safe_name = "".join(c if c not in r'\<>:"/\|?*' else "_" for c in name)
        return self.data_dir / f"character_{safe_name}.json"

    def _load_character(self, character_id: str) -> Character | None:
        path = self._get_character_path(character_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return Character(**data)

    def _save_character(self, character: Character) -> None:
        path = self._get_character_path(character.id)
        path.write_text(character.model_dump_json(indent=2), encoding="utf-8")
        # 同时保存为带名称的可读文件名
        name_path = self._get_character_path_by_name(character.name)
        name_path.write_text(character.model_dump_json(indent=2), encoding="utf-8")

    def _load_all_characters(self) -> list[Character]:
        seen: set[str] = set()
        characters = []
        for path in self.data_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                ch = Character(**data)
                if ch.id not in seen:
                    seen.add(ch.id)
                    characters.append(ch)
            except Exception:
                continue
        return characters

    def _generate_sheet_content(self, character: Character) -> str:
        trait_lines = "\n".join(f"- {t}" for t in character.traits) if character.traits else "- （暂无）"
        motivation_lines = "\n".join(f"- {m}" for m in character.motivations) if character.motivations else "- （暂无）"

        backstory = character.backstory or "（暂无背景故事）"

        sheet = f"""# 【{character.name}】

## 基本信息

- **作品**: {self._load_meta().get("novel_title", "未命名作品")}
- **角色名**: {character.name}
- **角色定位**: {character.role}
- **角色ID**: {character.id}

## 外貌特征

{character.description or "（暂无外貌描述）"}

## 性格特点

{trait_lines}

## 背景故事

{backstory}

## 核心动机与目标

{motivation_lines}

## 人际关系

{self._format_relationships(character)}

## 角色弧光进展

{self._format_arc_progression(character)}

---
*此文档由 CharacterTool 自动生成/更新，请勿直接修改 JSON 文件中的内容，统一通过工具维护角色信息。*
"""
        return sheet

    def _format_relationships(self, character: Character) -> str:
        if not character.relationships:
            return "（暂无已知关系）"
        lines = []
        all_chars = {c.id: c for c in self._load_all_characters()}
        for target_id, rel_desc in character.relationships.items():
            target_name = all_chars.get(target_id, None)
            lines.append(f"- **{target_name.name if target_name else target_id}**: {rel_desc}")
        return "\n".join(lines) if lines else "（暂无已知关系）"

    def _format_arc_progression(self, character: Character) -> str:
        if not character.arc_progression:
            return "（暂无弧光记录）"
        lines = []
        for arc_id, status in character.arc_progression.items():
            lines.append(f"- **{arc_id}**: {status}")
        return "\n".join(lines) if lines else "（暂无弧光记录）"

    async def execute(
        self,
        action: str,
        character_id: str | None = None,
        name: str | None = None,
        role: str | None = None,
        description: str | None = None,
        backstory: str | None = None,
        traits: list[str] | None = None,
        motivations: list[str] | None = None,
        target_id: str | None = None,
        relation_desc: str | None = None,
        novel_title: str | None = None,
        sheet_content: str | None = None,
        auto_generate_sheet: bool = True,
    ) -> ToolResult:
        try:
            if action == "create":
                return await self._create(
                    name or "Unknown", role or "supporting",
                    description or "", backstory or "",
                    traits or [], motivations or [],
                    novel_title, auto_generate_sheet,
                )
            elif action == "search":
                return await self._search(name)
            elif action == "update":
                return await self._update(
                    character_id, name, role,
                    description, backstory, traits, motivations,
                )
            elif action == "list":
                return await self._list(role)
            elif action == "delete":
                return await self._delete(character_id)
            elif action == "add_relation":
                return await self._add_relation(character_id, target_id, relation_desc or "")
            elif action == "read_sheet":
                return await self._read_sheet(character_id)
            elif action == "update_sheet":
                return await self._update_sheet(character_id, sheet_content or "")
            elif action == "generate_sheet":
                return await self._generate_sheet(character_id, novel_title)
            elif action == "set_novel_title":
                return await self._set_novel_title(novel_title or "")
            else:
                return ToolResult(success=False, content="", error=f"Unknown action: {action}")
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))

    async def _create(
        self, name: str, role: str, description: str, backstory: str,
        traits: list[str], motivations: list[str],
        novel_title: str | None, auto_generate_sheet: bool,
    ) -> ToolResult:
        # 检查是否已存在同名人物
        existing = self._load_all_characters()
        for ch in existing:
            if ch.name == name:
                return ToolResult(
                    success=True,
                    content=f"Character already exists: {ch.name} (id={ch.id}). Use update to modify.",
                )

        if novel_title:
            meta = self._load_meta()
            meta["novel_title"] = novel_title
            self._save_meta(meta)

        character = Character(
            id=str(uuid.uuid4()),
            name=name,
            role=role,
            description=description,
            backstory=backstory,
            traits=traits,
            motivations=motivations,
        )

        if auto_generate_sheet:
            sheet_content = self._generate_sheet_content(character)
            sheet_path = self._get_sheet_path(name)
            sheet_path.write_text(sheet_content, encoding="utf-8")
            character.character_sheet_path = str(sheet_path)
            character.character_sheet = sheet_content

        self._save_character(character)

        result_parts = [
            f"Character created: id={character.id}, name=\"{character.name}\", role={character.role}",
        ]
        if character.character_sheet_path:
            result_parts.append(f"Character sheet: {character.character_sheet_path}")

        return ToolResult(success=True, content="\n".join(result_parts))

    async def _search(self, name: str | None) -> ToolResult:
        characters = self._load_all_characters()
        if name:
            name_lower = name.lower()
            characters = [c for c in characters if name_lower in c.name.lower()]

        if not characters:
            return ToolResult(success=True, content=f"No characters found matching: {name or 'all'}")

        lines = []
        for ch in sorted(characters, key=lambda c: c.name):
            has_sheet = "📄" if ch.character_sheet_path else ""
            lines.append(f"[{ch.role}] {ch.name} {has_sheet} (id={ch.id}) - {ch.description[:80]}...")
        return ToolResult(success=True, content="Characters:\n" + "\n".join(lines))

    async def _update(
        self, character_id: str | None, name: str | None, role: str | None,
        description: str | None, backstory: str | None,
        traits: list[str] | None, motivations: list[str] | None,
    ) -> ToolResult:
        if not character_id:
            return ToolResult(success=False, content="", error="character_id is required for update action")
        character = self._load_character(character_id)
        if character is None:
            return ToolResult(success=False, content="", error=f"Character not found: {character_id}")

        name_changed = False
        if name is not None:
            name_changed = (name != character.name)
            character.name = name
        if role is not None:
            character.role = role
        if description is not None:
            character.description = description
        if backstory is not None:
            character.backstory = backstory
        if traits is not None:
            character.traits = traits
        if motivations is not None:
            character.motivations = motivations

        if name_changed:
            sheet_content = self._generate_sheet_content(character)
            sheet_path = self._get_sheet_path(character.name)
            sheet_path.write_text(sheet_content, encoding="utf-8")
            character.character_sheet_path = str(sheet_path)
            character.character_sheet = sheet_content

        self._save_character(character)
        return ToolResult(success=True, content=f"Character updated: id={character.id}, name=\"{character.name}\"")

    async def _list(self, role: str | None) -> ToolResult:
        all_characters = self._load_all_characters()
        if role:
            all_characters = [c for c in all_characters if c.role == role]

        if not all_characters:
            filter_text = f" (role={role})" if role else ""
            return ToolResult(success=True, content=f"No characters found{filter_text}.")

        lines = []
        for ch in sorted(all_characters, key=lambda c: (c.role, c.name)):
            trait_text = ", ".join(ch.traits[:5])
            has_sheet = f"📄 {ch.character_sheet_path}" if ch.character_sheet_path else "(无形象文档)"
            lines.append(
                f"[{ch.role}] {ch.name} (id={ch.id})\n"
                f"  Traits: {trait_text or 'none'}\n"
                f"  Description: {ch.description[:100]}...\n"
                f"  形象文档: {has_sheet}"
            )
        return ToolResult(success=True, content="Characters:\n" + "\n".join(lines))

    async def _delete(self, character_id: str | None) -> ToolResult:
        if not character_id:
            return ToolResult(success=False, content="", error="character_id is required for delete action")
        path = self._get_character_path(character_id)
        if not path.exists():
            return ToolResult(success=False, content="", error=f"Character not found: {character_id}")

        character = self._load_character(character_id)
        sheet_removed = False
        if character and character.character_sheet_path:
            old_path = Path(character.character_sheet_path)
            if old_path.exists():
                old_path.unlink()
                sheet_removed = True

        path.unlink()
        msg = f"Character deleted: {character_id}"
        if sheet_removed:
            msg += " (形象文档已同步删除)"
        return ToolResult(success=True, content=msg)

    async def _add_relation(
        self, character_id: str | None, target_id: str | None, relation_desc: str,
    ) -> ToolResult:
        if not character_id:
            return ToolResult(success=False, content="", error="character_id is required for add_relation action")
        if not target_id:
            return ToolResult(success=False, content="", error="target_id is required for add_relation action")
        character = self._load_character(character_id)
        if character is None:
            return ToolResult(success=False, content="", error=f"Character not found: {character_id}")
        target = self._load_character(target_id)
        if target is None:
            return ToolResult(success=False, content="", error=f"Target character not found: {target_id}")
        character.relationships[target_id] = relation_desc
        self._save_character(character)

        if character.character_sheet_path:
            sheet_content = self._generate_sheet_content(character)
            Path(character.character_sheet_path).write_text(sheet_content, encoding="utf-8")
            character.character_sheet = sheet_content
            self._save_character(character)

        return ToolResult(
            success=True,
            content=f"Added relation: {character.name} -> {target.name}: {relation_desc}",
        )

    async def _read_sheet(self, character_id: str | None) -> ToolResult:
        if not character_id:
            return ToolResult(success=False, content="", error="character_id is required for read_sheet action")
        character = self._load_character(character_id)
        if character is None:
            character = self._find_by_name(character_id)
        if character is None:
            return ToolResult(success=False, content="", error=f"Character not found: {character_id}")

        if character.character_sheet_path:
            path = Path(character.character_sheet_path)
            if path.exists():
                content = path.read_text(encoding="utf-8")
                return ToolResult(success=True, content=content)

        if character.character_sheet:
            return ToolResult(success=True, content=character.character_sheet)

        return ToolResult(
            success=True,
            content=f"No character sheet found for \"{character.name}\". Use 'generate_sheet' to create one.",
        )

    def _find_by_name(self, name: str) -> Character | None:
        for path in self.data_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("name") == name:
                    return Character(**data)
            except Exception:
                continue
        return None

    async def _update_sheet(self, character_id: str | None, sheet_content: str) -> ToolResult:
        if not character_id:
            return ToolResult(success=False, content="", error="character_id is required for update_sheet action")
        character = self._load_character(character_id)
        if character is None:
            return ToolResult(success=False, content="", error=f"Character not found: {character_id}")

        if not character.character_sheet_path:
            sheet_path = self._get_sheet_path(character.name)
            character.character_sheet_path = str(sheet_path)

        path = Path(character.character_sheet_path)
        path.write_text(sheet_content, encoding="utf-8")
        character.character_sheet = sheet_content
        self._save_character(character)

        return ToolResult(success=True, content=f"Character sheet updated: {character.character_sheet_path}")

    async def _generate_sheet(self, character_id: str | None, novel_title: str | None) -> ToolResult:
        if not character_id:
            return ToolResult(success=False, content="", error="character_id is required for generate_sheet action")

        if novel_title:
            meta = self._load_meta()
            meta["novel_title"] = novel_title
            self._save_meta(meta)

        character = self._load_character(character_id)
        if character is None:
            return ToolResult(success=False, content="", error=f"Character not found: {character_id}")

        sheet_content = self._generate_sheet_content(character)
        sheet_path = self._get_sheet_path(character.name)
        sheet_path.write_text(sheet_content, encoding="utf-8")
        character.character_sheet_path = str(sheet_path)
        character.character_sheet = sheet_content
        self._save_character(character)

        return ToolResult(
            success=True,
            content=f"Character sheet generated: {sheet_path}",
        )

    async def _set_novel_title(self, novel_title: str) -> ToolResult:
        meta = self._load_meta()
        old_title = meta.get("novel_title") or "(未设置)"
        meta["novel_title"] = novel_title
        self._save_meta(meta)
        return ToolResult(
            success=True,
            content=f"Novel title updated: \"{old_title}\" -> \"{novel_title}\"",
        )
