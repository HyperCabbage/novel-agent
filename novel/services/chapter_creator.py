from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from agent.agent import Agent
from agent.llm import LLMClient
from agent.core.types import Message
from agent.log import StructuredLogger

from novel.services.context_gatherer import ContinueContext, load_system_prompt
from novel.tools import ChapterTool


def build_agent_tools_create_only(tools: list, novel_data_dir: str, workspace_dir: str) -> list:
    agent_tools = list(tools)
    for i, t in enumerate(agent_tools):
        if t.name == "chapter":
            agent_tools[i] = ChapterTool(
                data_dir=novel_data_dir,
                workspace_dir=workspace_dir,
                allowed_actions={"create"},
            )
            break
    return agent_tools


def count_existing_chapters(chapters_data_dir: Path) -> set[int]:
    existing: set[int] = set()
    if chapters_data_dir.exists():
        import json as _json
        for f in chapters_data_dir.glob("*.json"):
            try:
                d = _json.loads(f.read_text(encoding="utf-8"))
                cn = d.get("chapter_number", 0)
                if d.get("content"):
                    existing.add(cn)
            except Exception:
                continue
    return existing


async def create_via_agent(
    llm_client: LLMClient,
    tools: list,
    ctx: ContinueContext,
    title: str,
    novel_data_dir: str,
    workspace_dir: str,
    logs_dir: Path,
    max_steps: int = 50,
) -> tuple[bool, str]:
    base_sp = load_system_prompt()
    continue_sp = (
        base_sp
        + "\n\n## 续写模式特殊指令\n\n"
        "当前处于续写模式。所有上下文信息（大纲、角色、前章摘要、高分范例）已在用户消息中提供。\n"
        "**不要**调用 chapter.read、character.read_sheet、novel_memory.recall_plot、quality_memory.recall_exemplars 等读取工具。\n"
        "直接使用 chapter 的 create 操作创建新章节即可。\n"
        "创建章节后，依次调用 quality_scorer.evaluate、novel_memory.record_plot、outline.update_progress。\n\n"
        "⚠️ 续写模式反模板特别提醒：\n"
        "你刚刚读了前几章的内容，**不要**模仿它们的结构。\n"
        "如果前几章都是以环境描写开头并以夕阳/月光结尾，本章必须用完全不同的开头和结尾。\n"
        "如果前几章每段动作后都紧跟「她意识到/她感到」的内心独白，本章必须大幅减少内心独白比例。\n"
    )

    agent_tools = build_agent_tools_create_only(tools, novel_data_dir, workspace_dir)

    agent = Agent(
        llm_client=llm_client,
        system_prompt=continue_sp,
        tools=agent_tools,
        max_steps=max_steps,
        workspace_dir=workspace_dir,
        logger=StructuredLogger(log_dir=logs_dir),
    )
    agent.set_approval_mode("never")

    user_message = ctx.build_user_message(title)
    agent.add_user_message(user_message)

    pre_chapters = count_existing_chapters(Path(workspace_dir) / novel_data_dir / "chapters")

    await agent.run()

    last_text = ""
    history = agent.get_history()
    for msg in reversed(history):
        if msg.role == "assistant" and msg.content:
            last_text = msg.content[:2000]
            break
    if last_text:
        (Path(workspace_dir) / "_agent_last_response.txt").write_text(last_text, encoding="utf-8")

    post_chapters = count_existing_chapters(Path(workspace_dir) / novel_data_dir / "chapters")
    if ctx.next_chapter_num in post_chapters and ctx.next_chapter_num not in pre_chapters:
        return True, last_text

    return False, last_text


async def create_via_direct(
    llm_client: LLMClient,
    tools: list,
    ctx: ContinueContext,
    title: str,
    novel_data_dir: str,
    workspace_dir: str,
) -> tuple[bool, str]:
    tool_map = {t.name: t for t in tools}
    ch_tool = tool_map.get("chapter")
    if not ch_tool:
        return False, "no chapter tool"

    fallback_context = ctx.full_text[:4000]
    direct_prompt = (
        f"你是专业小说作家，正在创作百合+TS+奇幻小说《{title}》。\n\n"
        f"以下是小说上下文（大纲、角色、前章信息、范例），请严格保持设定一致：\n\n"
        f"{fallback_context}\n\n"
        f"---\n"
        f"请创作第{ctx.next_chapter_num}章《{ctx.chapter_plan_title}》的完整正文。\n"
        f"概要: {ctx.chapter_plan_synopsis}\n\n"
        f"叙事与风格硬性要求（违反任何一条都会导致不合格）：\n"
        f"1. 禁止用「环境描写→人物出场→对话→肢体接触→内心独白→夕阳/月光收尾」的模板结构\n"
        f"2. 禁止用「清晨的阳光/月光洒在/夕阳染成」等雷同的环境描写开头\n"
        f"3. 禁止在章节结尾用「夕阳西下/月光下/望着远处」做收束——每章要用不同的结尾方式\n"
        f"4. 减少内心独白：不要每段动作后紧跟一段「她意识到/她感到/她发现」的心理分析\n"
        f"   - 用行动和细节代替独白：攥紧衣角、沉默地翻书、把写好的纸条揉成团\n"
        f"5. 对话要有真实感：角色之间应该有信息差、话说到一半被打断、不是每段对话都在推进情节\n"
        f"6. 禁止每章在相同位置（如倒数第3-4段）插入一段篇幅相近的内心反思段落\n"
        f"7. 不要把这章写成和前几章相同的叙事节奏——如果前几章偏舒缓，这章可以更紧凑\n"
        f"8. 章节开头不要重复前一章结尾的意象（如前章结尾是月光，本章开头就不再用月光）\n\n"
        f"写作技法建议（交替使用，不要只用一种）：\n"
        f"- 场景概写：用2-3句话概括一段时间（如「接下来三天，她每天夜里都借着月光缝裙子」）\n"
        f"- 细节停留：关键时刻用200-400字聚焦一个瞬间，叠加多种感官\n"
        f"- 物品视角：通过一枚掉落的纽扣、一封被反复折叠的信来传递情绪\n"
        f"- 潜文本对话：角色说的和想的是两回事，对话表面和内在存在张力\n"
        f"- 感官堆叠：不只视觉，还要有温度感（石板冰凉/手心滚烫）、声音（远处的钟声/近处的呼吸声）\n\n"
        f"字数要求: 至少1500字。\n"
        f"只输出正文内容，不要输出章节标题或任何分析性文字。"
    )

    resp = await llm_client.generate(messages=[
        Message(role="user", content=direct_prompt),
    ])
    raw = resp.content.strip()

    title_from_plan = ctx.chapter_plan_title
    body = raw
    for line in raw.split("\n"):
        s = line.strip()
        if s.startswith("##") or (s.startswith("第") and "章" in s):
            title_from_plan = s.lstrip("#").strip()
            idx = raw.index(line)
            body = raw[idx + len(line):].strip()
            break

    r = await ch_tool.execute(
        action="create", title=title_from_plan, content=body,
        chapter_number=ctx.next_chapter_num, arc_id=ctx.chapter_plan_arc_id or None,
    )
    if r.success:
        return True, f"direct: {r.content[:100]}"
    return False, f"direct save failed: {r.error}"


async def create_next_chapter(
    llm_client: LLMClient,
    tools: list,
    ctx: ContinueContext,
    title: str,
    novel_data_dir: str,
    workspace_dir: str,
    logs_dir: Path,
    max_steps: int = 50,
) -> tuple[bool, str, str]:
    _logger = logging.getLogger(__name__)

    success, agent_msg = await create_via_agent(
        llm_client, tools, ctx, title, novel_data_dir, workspace_dir, logs_dir, max_steps,
    )
    method = "agent"
    detail = agent_msg

    if not success:
        _logger.warning("Agent creation failed, cooling down 90s before direct fallback...")
        await asyncio.sleep(90.0)

        try:
            success, direct_msg = await create_via_direct(
                llm_client, tools, ctx, title, novel_data_dir, workspace_dir,
            )
            method = "direct"
            detail = direct_msg
        except Exception as e:
            method = "direct"
            detail = f"direct fallback error: {e}"
            _logger.error("Direct fallback also failed: %s", e)

    return success, method, detail