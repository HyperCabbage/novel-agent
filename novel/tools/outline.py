from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from agent.core.interfaces import Tool, ToolResult
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource
from novel.models.outline import Act, Arc, ChapterPlan, StoryOutline


class OutlineTool(Tool):
    def __init__(self, workspace_dir: str = ".", data_dir: str = "novel_data"):
        self.workspace_dir = Path(workspace_dir)
        self.data_dir = self.workspace_dir / data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._outline_path = self.data_dir / "outline.json"
        self._md_outline_path = self.workspace_dir / "outline.md"

    @property
    def name(self) -> str:
        return "outline"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.NOVEL_OUTLINE,
            risk_level=RiskLevel.WORKSPACE_WRITE,
            requires_approval=False,
            timeout_seconds=60,
        )

    @property
    def description(self) -> str:
        return (
            "Manage the story outline. Create or update the overall story structure including acts, "
            "arcs, and major plot events. The outline tracks the genre, premise, ending goal, "
            "and organizes chapters into narrative arcs for long-form storytelling."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["read", "update", "read_progress", "plan_chapters", "update_progress", "list_arcs", "expand_arc", "add_act", "add_arc"],
                    "description": "The action to perform on the outline. plan_chapters saves per-chapter plans. read_progress returns compact position context.",
                },
                "genre": {
                    "type": "string",
                    "description": "Novel genre (e.g., fantasy, sci-fi, romance).",
                },
                "premise": {
                    "type": "string",
                    "description": "The story premise/hook.",
                },
                "ending_goal": {
                    "type": "string",
                    "description": "The intended ending or climax goal.",
                },
                "act_name": {
                    "type": "string",
                    "description": "Name of the act to add.",
                },
                "act_synopsis": {
                    "type": "string",
                    "description": "Synopsis of the act.",
                },
                "arc_id": {
                    "type": "string",
                    "description": "Arc ID to expand.",
                },
                "arc_name": {
                    "type": "string",
                    "description": "Name of the arc to add.",
                },
                "arc_description": {
                    "type": "string",
                    "description": "Description of the arc.",
                },
                "act_index": {
                    "type": "integer",
                    "description": "Index of the act (0-based). Used by plan_chapters, add_arc, update_progress.",
                },
                "expanded_content": {
                    "type": "string",
                    "description": "Detailed expanded content for the arc.",
                },
                "chapter_target": {
                    "type": "integer",
                    "description": "Total target number of chapters for the novel (used by update action to auto-generate act/arc structure).",
                },
                "chapters_written": {
                    "type": "integer",
                    "description": "Number of chapters written so far for an act (used by update_progress action).",
                },
                "act_idx": {
                    "type": "integer",
                    "description": "0-based act index for update_progress action.",
                },
                "chapter_plans_json": {
                    "type": "string",
                    "description": "JSON string of chapter plans array for plan_chapters action. Each: {chapter_number, title, synopsis, key_points, arc_id}.",
                },
            },
            "required": ["action"],
        }

    def _load_outline(self) -> StoryOutline:
        if self._outline_path.exists():
            data = json.loads(self._outline_path.read_text(encoding="utf-8"))
            return StoryOutline(**data)
        return StoryOutline()

    def _save_outline(self, outline: StoryOutline) -> None:
        self._outline_path.write_text(outline.model_dump_json(indent=2), encoding="utf-8")
        
        # 同时保存为 Markdown，方便阅读
        md_content = "# 小说大纲\n\n"
        md_content += f"**类型：** {outline.genre or '未设置'}\n"
        md_content += f"**前提：** {outline.premise or '未设置'}\n"
        md_content += f"**结局目标：** {outline.ending_goal or '未设置'}\n"
        md_content += f"**当前弧：** {outline.current_arc_id or '未设置'}\n\n"
        
        for i, act in enumerate(outline.acts):
            md_content += f"## 第{i+1}幕：{act.name}\n\n"
            md_content += f"**摘要：** {act.synopsis}\n\n"
            md_content += f"**进度：** {act.chapters_written}/{act.chapters_planned} 章\n\n"
            
            for j, arc in enumerate(act.arcs):
                md_content += f"### 弧{j+1}：{arc.name}\n\n"
                md_content += f"**状态：** {arc.status}\n\n"
                md_content += f"**描述：**\n{arc.description}\n\n"
                if arc.major_events:
                    md_content += f"**关键事件：**\n"
                    for event in arc.major_events:
                        md_content += f"- {event}\n"
                    md_content += "\n"
                md_content += "---\n\n"
            if act.chapter_plans:
                md_content += "### 章节分计划\n\n"
                md_content += "| 章节 | 标题 | 概要 | 要点 |\n"
                md_content += "|------|------|------|------|\n"
                for cp in act.chapter_plans:
                    kp = ', '.join(cp.key_points) if cp.key_points else '-'
                    md_content += f"| 第{cp.chapter_number}章 | {cp.title} | {cp.synopsis} | {kp} |\n"
                md_content += "\n"
        
        self._md_outline_path.write_text(md_content, encoding="utf-8")

    async def execute(
        self,
        action: str,
        genre: str | None = None,
        premise: str | None = None,
        ending_goal: str | None = None,
        act_name: str | None = None,
        act_synopsis: str | None = None,
        arc_id: str | None = None,
        arc_name: str | None = None,
        arc_description: str | None = None,
        act_index: int | None = None,
        expanded_content: str | None = None,
        chapter_target: int = 5,
        chapters_written: int | None = None,
        act_idx: int | None = None,
        chapter_plans_json: str | None = None,
    ) -> ToolResult:
        try:
            if action == "read":
                return await self._read()
            elif action == "update":
                return await self._update(genre, premise, ending_goal, chapter_target=chapter_target)
            elif action == "read_progress":
                return await self._read_progress()
            elif action == "plan_chapters":
                return await self._plan_chapters(act_index or 0, chapter_plans_json or "[]")
            elif action == "update_progress":
                return await self._update_progress(act_idx or 0, chapters_written or 0)
            elif action == "list_arcs":
                return await self._list_arcs()
            elif action == "expand_arc":
                return await self._expand_arc(arc_id, expanded_content)
            elif action == "add_act":
                return await self._add_act(act_name or "New Act", act_synopsis or "")
            elif action == "add_arc":
                return await self._add_arc(arc_name or "New Arc", arc_description or "", act_index or 0)
            else:
                return ToolResult(success=False, content="", error=f"Unknown action: {action}")
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))

    async def _read(self) -> ToolResult:
        outline = self._load_outline()
        if not outline.acts and not outline.premise:
            return ToolResult(success=True, content="No outline created yet. Use 'update' action to set genre, premise, and ending_goal, then add acts and arcs.")

        content = f"Genre: {outline.genre or 'not set'}\nPremise: {outline.premise or 'not set'}\nEnding Goal: {outline.ending_goal or 'not set'}\nCurrent Arc: {outline.current_arc_id or 'none'}\n"
        content += f"\nActs ({len(outline.acts)}):\n"

        for i, act in enumerate(outline.acts):
            content += f"\n  Act {i + 1}: {act.name} ({act.chapters_written}/{act.chapters_planned} chapters)\n"
            content += f"    Synopsis: {act.synopsis}\n"
            for j, arc in enumerate(act.arcs):
                content += f"    Arc {j + 1}: {arc.name} [{arc.status}] (id={arc.id})\n"
                content += f"      {arc.description}\n"
                if arc.major_events:
                    content += f"      Events: {', '.join(arc.major_events)}\n"

        return ToolResult(success=True, content=content)

    async def _update(self, genre: str | None, premise: str | None, ending_goal: str | None, chapter_target: int = 5) -> ToolResult:
        outline = self._load_outline()
        is_first_update = not outline.genre and not outline.premise and not outline.acts

        updated = []
        if genre is not None:
            outline.genre = genre
            updated.append(f"genre={genre}")
        if premise is not None:
            outline.premise = premise
            updated.append("premise")
        if ending_goal is not None:
            outline.ending_goal = ending_goal
            updated.append("ending_goal")

        if is_first_update and (genre or premise):
            ch1 = max(1, chapter_target // 5)
            ch3 = max(1, chapter_target // 5)
            ch2 = max(1, chapter_target - ch1 - ch3)

            arc1_1 = Arc(id=f"arc_{uuid.uuid4().hex[:8]}", name="相遇与身份危机", status="active",
                          description="TS主角在新身份下与百合对象初遇，身份危机与情感萌芽同步展开",
                          major_events=["TS身份形成", "初遇百合对象", "情感萌芽"])
            arc2_1 = Arc(id=f"arc_{uuid.uuid4().hex[:8]}", name="试探与内心挣扎", status="pending",
                          description="两人关系深入，TS主角在性别认同与情感渴望间反复拉扯",
                          major_events=["TS身份隐患埋下", "百合情感升温", "身份危机爆发"])
            arc2_2 = Arc(id=f"arc_{uuid.uuid4().hex[:8]}", name="危机与真相大白", status="pending",
                          description="TS身份暴露，关系面临考验，真心在冲突后得到确认",
                          major_events=["身份暴露", "冲突与考验", "百合双向奔赴"])
            arc3_1 = Arc(id=f"arc_{uuid.uuid4().hex[:8]}", name="接纳与共同未来", status="pending",
                          description="TS主角接纳自身身份，与百合恋人共同规划未来，结局收束",
                          major_events=["身份认同", "共同未来", "结局收束"])

            act1 = Act(name="第一幕：相遇", synopsis="TS主角在新身份下与百合对象初遇，身份危机与情感萌芽同步展开",
                       chapters_planned=ch1, chapters_written=0, arcs=[arc1_1])
            act2 = Act(name="第二幕：考验", synopsis="两人关系深入，TS主角在性别认同与情感渴望间反复拉扯，身份暴露引发危机",
                       chapters_planned=ch2, chapters_written=0, arcs=[arc2_1, arc2_2])
            act3 = Act(name="第三幕：接纳", synopsis="TS主角接纳自身身份，与百合恋人双向奔赴，构建共同未来",
                       chapters_planned=ch3, chapters_written=0, arcs=[arc3_1])

            outline.acts = [act1, act2, act3]
            outline.current_arc_id = arc1_1.id
            outline.total_chapters = chapter_target
            updated.append(f"acts_generated(第1幕{ch1}章+第2幕{ch2}章+第3幕{ch3}章)")

        self._save_outline(outline)
        return ToolResult(success=True, content=f"Outline updated: {', '.join(updated)}")

    async def _list_arcs(self) -> ToolResult:
        outline = self._load_outline()
        all_arcs: list[tuple[int, int, Arc]] = []
        for ai, act in enumerate(outline.acts):
            for aj, arc in enumerate(act.arcs):
                all_arcs.append((ai, aj, arc))

        if not all_arcs:
            return ToolResult(success=True, content="No arcs defined yet.")

        lines = []
        for ai, aj, arc in all_arcs:
            chapter_count = len(arc.chapter_ids)
            lines.append(
                f"[{arc.status}] {arc.name} (id={arc.id}, act={outline.acts[ai].name}, "
                f"chapters={chapter_count}, events={len(arc.major_events)})"
            )
        return ToolResult(success=True, content="Story Arcs:\n" + "\n".join(lines))

    async def _expand_arc(self, arc_id: str | None, expanded_content: str | None) -> ToolResult:
        if not arc_id:
            return ToolResult(success=False, content="", error="arc_id is required for expand_arc action")
        if not expanded_content:
            return ToolResult(success=False, content="", error="expanded_content is required for expand_arc action")
        outline = self._load_outline()
        found = False
        for act in outline.acts:
            for arc in act.arcs:
                if arc.id == arc_id:
                    arc.description += f"\n[Expanded]\n{expanded_content}"
                    found = True
                    break
            if found:
                break
        if not found:
            return ToolResult(success=False, content="", error=f"Arc not found: {arc_id}")
        self._save_outline(outline)
        return ToolResult(success=True, content=f"Arc expanded: {arc_id}")

    async def _add_act(self, act_name: str, act_synopsis: str) -> ToolResult:
        outline = self._load_outline()
        act = Act(name=act_name, synopsis=act_synopsis)
        outline.acts.append(act)
        self._save_outline(outline)
        return ToolResult(
            success=True,
            content=f"Act added: {act_name}. Total acts: {len(outline.acts)}",
        )

    async def _plan_chapters(self, act_index: int, chapter_plans_json: str) -> ToolResult:
        outline = self._load_outline()
        if act_index < 0 or act_index >= len(outline.acts):
            return ToolResult(success=False, content="", error=f"Act index {act_index} out of range (0-{len(outline.acts)-1})")
        try:
            plans_data = json.loads(chapter_plans_json)
        except json.JSONDecodeError as e:
            return ToolResult(success=False, content="", error=f"Invalid chapter_plans_json: {e}")
        chapter_plans = [ChapterPlan(**p) for p in plans_data]
        outline.acts[act_index].chapter_plans = chapter_plans
        self._save_outline(outline)
        return ToolResult(
            success=True,
            content=f"Saved {len(chapter_plans)} chapter plans for act {act_index} ({outline.acts[act_index].name})",
        )

    async def _read_progress(self) -> ToolResult:
        import json as _json
        outline = self._load_outline()
        if not outline.acts:
            return ToolResult(success=False, content="", error="No outline found. Use update action first.")

        chapters_dir = self.data_dir / "chapters"
        actual_chapter_numbers: set[int] = set()
        if chapters_dir.exists():
            for cf in chapters_dir.glob("*.json"):
                try:
                    d = _json.loads(cf.read_text(encoding="utf-8"))
                    cn = d.get("chapter_number", 0)
                    if cn > 0 and d.get("content"):
                        actual_chapter_numbers.add(cn)
                except Exception:
                    continue

        total_chapters = outline.total_chapters or sum(a.chapters_planned for a in outline.acts)
        total_written = len(actual_chapter_numbers)
        remaining = max(0, total_chapters - total_written)
        is_final_batch = remaining <= 1

        lines = [
            f"总章节规划: {total_chapters}章 | 已写: {total_written}章 | 剩余: {remaining}章",
            f"故事类型: {outline.genre}",
            f"结局目标: {outline.ending_goal or '未设定'}",
            f"{'⚠️ 这是最后一章！必须收束所有伏笔，写出完整结局！' if is_final_batch and total_written > 0 else ''}",
            "---",
        ]
        for i, act in enumerate(outline.acts):
            status_parts = [f"第{i+1}幕: {act.name}", f"计划{act.chapters_planned}章", f"已写{act.chapters_written}章"]
            if act.chapters_written >= act.chapters_planned:
                status_parts.append("[已完成]")
            else:
                status_parts.append("[进行中]")
            lines.append(" | ".join(status_parts))

            if act.chapter_plans:
                for cp in act.chapter_plans:
                    marker = " ✓" if cp.chapter_number <= total_written else ""
                    lines.append(f"  第{cp.chapter_number}章{marker}: {cp.title} — {cp.synopsis}")
        lines.append("---")
        lines.append(
            f"下一章: 第{total_written + 1}章 | "
            f"当前进度: {total_written}/{total_chapters} "
            f"({'结局章！' if remaining == 0 else f'还应继续写{remaining}章'})"
        )
        next_chapter_num = total_written + 1
        next_plan_text = ""
        for act in outline.acts:
            for cp in act.chapter_plans:
                if cp.chapter_number == next_chapter_num:
                    next_plan_text = (
                        f"\n下一章计划: 第{cp.chapter_number}章《{cp.title}》\n"
                        f"概要: {cp.synopsis}\n"
                        f"要点: {', '.join(cp.key_points) if cp.key_points else '按大纲自由发挥'}"
                    )
                    break
            if next_plan_text:
                break
        if next_plan_text:
            lines.append(next_plan_text)
        lines.append("---")

        characters_dir = self.data_dir / "characters"
        if characters_dir.exists():
            seen_ids: set[str] = set()
            char_lines = []
            for cf in sorted(characters_dir.glob("*.json")):
                if cf.name.startswith("character_"):
                    continue
                try:
                    d = _json.loads(cf.read_text(encoding="utf-8"))
                    name = d.get("name", "?")
                    role = d.get("role", "?")
                    cid = d.get("id", str(cf.stem))
                    if cid in seen_ids:
                        continue
                    seen_ids.add(cid)
                    char_lines.append(f"  [{role}] {name} (id={cid})")
                except Exception:
                    continue
            if char_lines:
                lines.append("角色列表:")
                lines.extend(char_lines)

        return ToolResult(success=True, content="\n".join(lines))

    async def _add_arc(self, arc_name: str, arc_description: str, act_index: int) -> ToolResult:
        outline = self._load_outline()
        if act_index < 0 or act_index >= len(outline.acts):
            return ToolResult(success=False, content="", error=f"Invalid act_index: {act_index}. Valid range: 0-{len(outline.acts) - 1}")
        arc = Arc(id=str(uuid.uuid4()), name=arc_name, description=arc_description)
        outline.acts[act_index].arcs.append(arc)
        outline.current_arc_id = arc.id
        self._save_outline(outline)
        return ToolResult(
            success=True,
            content=f"Arc added: \"{arc_name}\" (id={arc.id}) to Act \"{outline.acts[act_index].name}\"",
        )

    async def _update_progress(self, act_idx: int, chapters_written: int) -> ToolResult:
        outline = self._load_outline()
        if act_idx < 0 or act_idx >= len(outline.acts):
            return ToolResult(success=False, content="", error=f"Invalid act_idx: {act_idx}")
        outline.acts[act_idx].chapters_written = chapters_written
        if chapters_written >= outline.acts[act_idx].chapters_planned and act_idx + 1 < len(outline.acts):
            next_act = outline.acts[act_idx + 1]
            if next_act.arcs:
                outline.current_arc_id = next_act.arcs[0].id
                next_act.arcs[0].status = "active"
        self._save_outline(outline)
        total_planned = sum(a.chapters_planned for a in outline.acts)
        total_written = sum(a.chapters_written for a in outline.acts)
        total_chapters = outline.total_chapters or total_planned
        remaining = max(0, total_chapters - total_written)
        ending_hint = "⚠️ 只剩最后1章，必须开始收尾写结局！" if remaining == 1 else ("" if remaining > 1 else "🎉 所有章节已完成！")
        return ToolResult(
            success=True,
            content=f"Progress: Act {act_idx+1} {chapters_written}/{outline.acts[act_idx].chapters_planned} ch. Overall {total_written}/{total_planned} ch. {ending_hint}",
        )
