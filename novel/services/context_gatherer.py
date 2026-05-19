from __future__ import annotations

import asyncio
import json as _json
import re as _re
from dataclasses import dataclass
from pathlib import Path




@dataclass
class ContinueContext:
    outline_progress: str = ""
    chapter_list: str = ""
    exemplars: str = ""
    character_profiles: str = ""
    next_chapter_num: int = 1
    chapter_plan_title: str = ""
    chapter_plan_synopsis: str = ""
    chapter_plan_arc_id: str = ""
    remaining: int | None = None
    full_text: str = ""

    def build_user_message(self, title: str, prompt_extra: str = "") -> str:
        msg = (
            f"请继续创作《{title}》的下一章。\n\n"
            f"以下是当前小说的完整进度、大纲规划、角色列表和高质量范例。"
            f"你不需要读取任何文件——所有需要的信息已在下方。\n\n"
            f"⚠️ 叙事多样性硬性要求：\n"
            f"- 不要复用前一章的开头方式（如前章用环境描写开头，本章就用动作或对话开头）\n"
            f"- 不要用「清晨的阳光/月光洒在/夕阳染成」等雷同的环境描写开头\n"
            f"- 不要在章节结尾用「夕阳西下/月光下/望着远处」做收束\n"
            f"- 减少「她意识到/她感到/她发现」的内心独白，用行动和细节传达情感\n"
            f"- 不要让这章的叙事节奏和前几章相同（如前三章都偏舒缓，本章应更紧凑）\n\n"
            f"请完成以下操作（直接调用工具，不要只做文字描述）：\n"
            f"- 用 chapter 工具创建第{self.next_chapter_num}章（正文内容至少1000字）\n"
            f"- 用 quality_scorer 对新章评分\n"
            f"- 用 novel_memory 记录本章情节\n"
            f"- 用 outline 的 update_progress 更新进度\n"
            f"{prompt_extra}\n\n"
            f"--- 上下文开始 ---\n\n{self.full_text}\n\n--- 上下文结束 ---"
        )
        return msg


def load_system_prompt() -> str:
    prompt_path = Path(__file__).parent.parent / "config" / "system_prompt.md"
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8")
    return "You are a novel writing assistant."


async def _call_outline_progress(tool_map: dict, workspace_dir: str) -> str:
    outline_tool = tool_map.get("outline")
    if not outline_tool:
        return ""
    try:
        r = await outline_tool.execute(action="read_progress")
        if r.success:
            return r.content
        return f"[outline read_progress failed: {r.error}]"
    except Exception as e:
        return f"[outline read_progress failed: {e}]"


async def _call_chapter_list(tool_map: dict) -> str:
    chapter_tool = tool_map.get("chapter")
    if not chapter_tool:
        return ""
    try:
        r = await chapter_tool.execute(action="list")
        if r.success:
            return f"章节列表:\n{r.content}"
        return ""
    except Exception:
        return ""


async def _call_exemplars(tool_map: dict) -> str:
    quality_mem = tool_map.get("quality_memory")
    if not quality_mem:
        return ""
    try:
        r = await quality_mem.execute(action="recall_exemplars", top_n=2)
        if r.success:
            return r.content
        return ""
    except Exception:
        return ""


async def _call_character_profiles(tool_map: dict, workspace_dir: str) -> str:
    character_tool = tool_map.get("character")
    if not character_tool:
        return ""
    try:
        r = await character_tool.execute(action="list")
        if not r.success:
            return ""
        char_lines = ["角色详细档案:"]
        char_data_dir = Path(workspace_dir) / "novel_data" / "characters"
        for cf in sorted(char_data_dir.glob("*.json")):
            if cf.name.startswith("character_"):
                continue
            try:
                d = _json.loads(cf.read_text(encoding="utf-8"))
                name = d.get("name", "?")
                role = d.get("role", "?")
                desc = d.get("description", "")
                backstory = d.get("backstory", "")
                char_lines.append(f"  [{role}] {name}: {desc}")
                if backstory:
                    char_lines.append(f"    背景: {backstory}")
            except Exception:
                continue
        return "\n".join(char_lines)
    except Exception:
        return ""


async def gather_continue_context_parallel(tools: list, workspace_dir: str) -> ContinueContext:
    tool_map = {t.name: t for t in tools}

    outline_result = await _call_outline_progress(tool_map, workspace_dir)
    await asyncio.sleep(1.0)
    chapters_result = await _call_chapter_list(tool_map)
    await asyncio.sleep(1.0)
    exemplars_result = await _call_exemplars(tool_map)
    await asyncio.sleep(1.0)
    character_result = await _call_character_profiles(tool_map, workspace_dir)

    ctx = ContinueContext()

    ctx.outline_progress = outline_result if not isinstance(outline_result, Exception) else ""
    ctx.chapter_list = chapters_result if not isinstance(chapters_result, Exception) else ""
    ctx.exemplars = exemplars_result if not isinstance(exemplars_result, Exception) else ""
    ctx.character_profiles = character_result if not isinstance(character_result, Exception) else ""

    parts = [p for p in [ctx.outline_progress, ctx.chapter_list, ctx.exemplars, ctx.character_profiles] if p]
    ctx.full_text = "\n\n---\n\n".join(parts)

    m = _re.search(r"下一章:\s*第(\d+)章", ctx.full_text)
    remaining_match = _re.search(r"剩余[:\s]*(\d+)章", ctx.full_text)
    ctx.remaining = int(remaining_match.group(1)) if remaining_match else None
    ctx.next_chapter_num = int(m.group(1)) if m else 1

    pm = _re.search(r"下一章计划:\s*第\d+章《(.+?)》", ctx.full_text)
    if pm:
        ctx.chapter_plan_title = pm.group(1)
        sm = _re.search(r"概要:\s*(.+?)\n", ctx.full_text[pm.end():] if pm else ctx.full_text)
        if sm:
            ctx.chapter_plan_synopsis = sm.group(1)

    arc_m = _re.search(r"第\d+章:\s*[^：：]*\s*—\s*(.+?)(?:\n|$)", ctx.outline_progress)
    if arc_m:
        ctx.chapter_plan_arc_id = arc_m.group(1).strip()

    return ctx