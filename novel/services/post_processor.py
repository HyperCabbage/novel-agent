from __future__ import annotations

import asyncio
import json as _json
import re as _re
from pathlib import Path


async def _do_score(tool_map: dict, workspace_dir: str, novel_data_dir: str, next_chapter_num: int) -> str:
    scorer = tool_map.get("quality_scorer")
    if not scorer:
        return ""

    chapters_data_dir = Path(workspace_dir) / novel_data_dir / "chapters"
    target_id = None
    for f in chapters_data_dir.glob("*.json"):
        try:
            d = _json.loads(f.read_text(encoding="utf-8"))
            if d.get("chapter_number") == next_chapter_num and d.get("content"):
                target_id = d.get("id")
                break
        except Exception:
            continue
    if not target_id:
        return "[no chapter id found]"

    sr = await scorer.execute(action="evaluate", chapter_id=target_id)
    if sr.success:
        raw = sr.content

        json_match = _re.search(r"\{[\s\S]*\}", raw)
        if json_match:
            try:
                parsed = _json.loads(json_match.group())
                dims = parsed.get("dimensions", {})
                total = parsed.get("total_score", 0)
                lines = [
                    f"评分结果: {total}/100 [{parsed.get('verdict', '?')}]",
                    f"  情节连贯性: {dims.get('plot_coherence', 0)}/20",
                    f"  人物一致性: {dims.get('character_consistency', 0)}/20",
                    f"  文笔质量: {dims.get('prose_quality', 0)}/20",
                    f"  核心主题: {dims.get('core_theme', 0)}/20",
                    f"  完成度: {dims.get('completeness', 0)}/20",
                ]
                summary = parsed.get("summary", "")
                if summary:
                    lines.append(f"\n评价: {summary}")
                issues = parsed.get("issues", [])
                if issues:
                    lines.append("\n问题:")
                    for issue in issues:
                        lines.append(f"  - {issue}")
                return "\n".join(lines)
            except Exception:
                pass

        return raw[:300]

    return f"[score failed: {sr.error}]"


async def _do_memory(tool_map: dict, chapter_plan_title: str, chapter_plan_synopsis: str, next_chapter_num: int) -> str:
    nm = tool_map.get("novel_memory")
    if not nm:
        return ""
    try:
        await nm.execute(
            action="record_plot",
            thread_name=f"第{next_chapter_num}章: {chapter_plan_title}",
            content=chapter_plan_synopsis,
            related_chapters=[str(next_chapter_num)],
            related_characters=[],
        )
        return "ok"
    except Exception as e:
        return f"[memory failed: {e}]"


async def _do_outline(tool_map: dict, next_chapter_num: int) -> str:
    ot = tool_map.get("outline")
    if not ot:
        return ""
    try:
        await ot.execute(
            action="update_progress",
            act_idx=0, chapters_written=next_chapter_num,
        )
        return "ok"
    except Exception as e:
        return f"[outline failed: {e}]"


async def post_process_chapter(
    tools: list,
    ctx,  # ContinueContext
    workspace_dir: str,
    novel_data_dir: str,
) -> dict:
    tool_map = {t.name: t for t in tools}

    results = await asyncio.gather(
        _do_score(tool_map, workspace_dir, novel_data_dir, ctx.next_chapter_num),
        _do_memory(tool_map, ctx.chapter_plan_title, ctx.chapter_plan_synopsis, ctx.next_chapter_num),
        _do_outline(tool_map, ctx.next_chapter_num),
        return_exceptions=True,
    )

    return {
        "score": results[0] if not isinstance(results[0], Exception) else str(results[0]),
        "memory": results[1] if not isinstance(results[1], Exception) else str(results[1]),
        "outline": results[2] if not isinstance(results[2], Exception) else str(results[2]),
    }