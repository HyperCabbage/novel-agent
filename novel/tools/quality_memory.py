from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent.core.interfaces import Tool, ToolResult
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource

from novel.models.quality import ChapterExemplar, QualityMemoryStore


class QualityMemoryTool(Tool):
    def __init__(self, workspace_dir: str = ".", data_dir: str = "novel_data"):
        self.workspace_dir = Path(workspace_dir)
        self.data_dir = self.workspace_dir / data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._memory_path = self.data_dir / "quality_memory.json"
        self._md_path = self.workspace_dir / "quality_memory.md"

    @property
    def name(self) -> str:
        return "quality_memory"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.NOVEL_QUALITY,
            risk_level=RiskLevel.READONLY,
            requires_approval=False,
            timeout_seconds=30,
        )

    @property
    def description(self) -> str:
        return (
            "Retrieve and manage high-quality chapter exemplars. "
            "Use `recall_exemplars` before writing a new chapter to get references "
            "of your own best writing for style guidance. "
            "Use `get_writing_tips` to extract common successful techniques "
            "from your highest-scored chapters."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "recall_exemplars",
                        "get_writing_tips",
                        "list_exemplars",
                        "get_stats",
                    ],
                    "description": "操作类型",
                },
                "top_n": {
                    "type": "integer",
                    "description": "返回前 N 个最高分范例，默认 3",
                },
                "chapter_id": {
                    "type": "string",
                    "description": "按章节 ID 查询特定范例",
                },
            },
            "required": ["action"],
        }

    def _load_store(self) -> QualityMemoryStore:
        if self._memory_path.exists():
            try:
                return QualityMemoryStore(
                    **json.loads(self._memory_path.read_text(encoding="utf-8"))
                )
            except Exception:
                pass
        return QualityMemoryStore()

    def _sync_markdown(self, store: QualityMemoryStore) -> None:
        md = "# 小说质量记忆\n\n"
        md += f"**高分范例数**: {len(store.exemplars)}\n"
        md += f"**平均分**: {store.average_score:.1f}\n"
        md += f"**最高分**: {store.best_score} (章节 {store.best_chapter_id})\n\n"

        for e in sorted(store.exemplars, key=lambda x: x.score, reverse=True):
            md += f"## 第{e.chapter_number}章《{e.title}》({e.score}分)\n\n"
            md += f"**评价**: {e.summary}\n\n"
            if e.writing_techniques:
                md += "**成功技法**:\n"
                for t in e.writing_techniques:
                    md += f"- {t}\n"
                md += "\n"
            md += f"**最佳段落**:\n\n> {e.best_paragraph}\n\n"
            md += "---\n\n"

        self._md_path.write_text(md, encoding="utf-8")

    async def execute(
        self,
        action: str,
        top_n: int = 3,
        chapter_id: str | None = None,
    ) -> ToolResult:
        try:
            if action == "recall_exemplars":
                return await self._recall_exemplars(top_n, chapter_id)
            elif action == "get_writing_tips":
                return await self._get_writing_tips(top_n)
            elif action == "list_exemplars":
                return await self._list_exemplars()
            elif action == "get_stats":
                return await self._get_stats()
            else:
                return ToolResult(success=False, content="", error=f"Unknown action: {action}")
        except Exception as e:
            return ToolResult(success=False, content="", error=str(e))

    async def _recall_exemplars(
        self, top_n: int, chapter_id: str | None
    ) -> ToolResult:
        store = self._load_store()
        self._sync_markdown(store)

        if chapter_id:
            matched = [e for e in store.exemplars if e.chapter_id == chapter_id]
            if not matched:
                return ToolResult(
                    success=True,
                    content=f"未找到章节 {chapter_id} 的高分记录。",
                )
            e = matched[0]
            return ToolResult(
                success=True,
                content=(
                    f"### 第{e.chapter_number}章《{e.title}》({e.score}分)\n"
                    f"\n**最佳段落**:\n> {e.best_paragraph}\n"
                    f"\n**成功技法**: {', '.join(e.writing_techniques) if e.writing_techniques else '无记录'}"
                ),
            )

        if not store.exemplars:
            return ToolResult(
                success=True,
                content="暂无高分范例。完成评分后会逐步积累。",
            )

        top = sorted(store.exemplars, key=lambda e: e.score, reverse=True)[:top_n]
        lines = [f"### 前 {len(top)} 个高分章节范例\n"]
        for e in top:
            dims = e.dimensions
            lines.append(
                f"#### 第{e.chapter_number}章《{e.title}》({e.score}/100)\n"
                f"  情节连贯性:{dims.plot_coherence}/20 "
                f"人物一致性:{dims.character_consistency}/20 "
                f"文笔:{dims.prose_quality}/20 "
                f"主题:{dims.core_theme}/20 "
                f"完成度:{dims.completeness}/20\n"
                f"\n  **最佳段落**:\n  > {e.best_paragraph[:300]}\n"
                f"\n  **成功技法**: {', '.join(e.writing_techniques[:5]) if e.writing_techniques else '无记录'}\n"
            )
            lines.append("---")

        lines.append(
            "\n请在创作新章节时参考以上范例的写作风格和技巧，保持同等质量。"
        )
        return ToolResult(success=True, content="\n".join(lines))

    async def _get_writing_tips(self, top_n: int) -> ToolResult:
        store = self._load_store()

        if not store.exemplars:
            return ToolResult(
                success=True,
                content="暂无高分范例，无法提取写作技巧。",
            )

        top = sorted(store.exemplars, key=lambda e: e.score, reverse=True)[:top_n]
        technique_counts: dict[str, int] = {}
        for e in top:
            for t in e.writing_techniques:
                technique_counts[t] = technique_counts.get(t, 0) + 1

        lines = [f"### 高分章节常用写作技巧 (基于前 {len(top)} 个范例)\n"]
        if technique_counts:
            for tech, count in sorted(
                technique_counts.items(), key=lambda x: x[1], reverse=True
            ):
                lines.append(f"- **{tech}** (出现 {count} 次)")
        else:
            lines.append("暂无技巧记录。")

        lines.append(
            f"\n**平均分**: {store.average_score:.1f}"
            f"\n**最佳成绩**: {store.best_score}分 (第 {store.best_chapter_id} 章)"
        )
        return ToolResult(success=True, content="\n".join(lines))

    async def _list_exemplars(self) -> ToolResult:
        store = self._load_store()

        if not store.exemplars:
            return ToolResult(success=True, content="暂无高分范例。")

        lines = [f"高分范例列表 ({len(store.exemplars)} 个):"]
        for e in sorted(store.exemplars, key=lambda x: x.score, reverse=True):
            lines.append(
                f"  {e.score}分 - 第{e.chapter_number}章《{e.title}》"
                f" (id={e.chapter_id})"
            )
        return ToolResult(success=True, content="\n".join(lines))

    async def _get_stats(self) -> ToolResult:
        store = self._load_store()

        if not store.exemplars:
            return ToolResult(success=True, content="暂无质量数据。")

        lines = [
            "=== 小说质量记忆统计 ===",
            f"高分范例数: {len(store.exemplars)}",
            f"平均分: {store.average_score:.1f}",
            f"最高分: {store.best_score} (章节 {store.best_chapter_id})",
            "",
            "各章节分数:",
        ]

        for e in sorted(store.exemplars, key=lambda x: x.chapter_number):
            lines.append(f"  第{e.chapter_number}章《{e.title}》: {e.score}分")

        return ToolResult(success=True, content="\n".join(lines))
