from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.core.interfaces import Tool, ToolResult
from agent.core.types import Message
from agent.llm import LLMClient
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource

from novel.models.chapter import Chapter
from novel.models.quality import ChapterScore, DimensionScores, QualityMemoryStore

logger = logging.getLogger(__name__)

QUALITY_MIN_SCORE = 70
QUALITY_MAX_ATTEMPTS = 3
QUALITY_THRESHOLD_STEP = 5

SCORER_SYSTEM_PROMPT = """你是一位资深小说编辑，擅长从多个维度评估小说章节质量。
你需要严格按 JSON 格式输出评分结果，不要输出任何 JSON 之外的内容。"""

SCORER_USER_TEMPLATE = """请对以下小说章节进行专业评分。

## 评分维度（每项 0-20 分，总分 0-100）

1. **情节连贯性 (plot_coherence)**：与已有情节是否一致，逻辑是否自洽，伏笔处理是否恰当
2. **人物一致性 (character_consistency)**：角色言行是否符合其设定的人格、背景和情感状态
3. **文笔质量 (prose_quality)**：描写是否细腻生动，对话是否自然，节奏把控是否得当
4. **核心主题 (core_theme)**：TS 身份刻画是否深入，百合情感发展是否动人，反差感呈现是否到位
5. **完成度 (completeness)**：字数是否达标（>800字），情节是否完整，是否有明确的开头结尾

## 已有作品设定
{context}

## 待评分章节
**标题**: {title}
**章节号**: 第{chapter_number}章
**字数**: {word_count}

**内容**:
{content}

{feedback_section}

## 评分输出（严格 JSON 格式，不要额外内容）
{{
  "total_score": [请填入你的总分, 0-100],
  "dimensions": {{
    "plot_coherence": [情节连贯性得分, 0-20],
    "character_consistency": [人物一致性得分, 0-20],
    "prose_quality": [文笔质量得分, 0-20],
    "core_theme": [核心主题得分, 0-20],
    "completeness": [完成度得分, 0-20]
  }},
  "summary": "整体评价，100字以内",
  "issues": ["具体问题1", "具体问题2"],
  "verdict": "PASS",
  "best_paragraph": "本章最佳段落的原文引用，不超过200字",
  "writing_techniques": ["使用的写作技巧1", "技巧2"]
}}

重要: 请根据实际内容认真打分，不要使用示例中的固定数字。每个维度给出真实的、有区分的分数。
各维度总分必须等于 total_score。verdict 为 "PASS"（总分>=70）或 "FAIL"（总分<70）。
best_paragraph 引用本章写得最好的一段原文。
writing_techniques 列出本章成功运用的写作技巧。"""


def _extract_json(text: str) -> dict | None:
    json_match = re.search(r"\{[\s\S]*\}", text)
    if not json_match:
        return None
    try:
        return json.loads(json_match.group())
    except json.JSONDecodeError:
        return None


class QualityScorerTool(Tool):
    def __init__(
        self,
        workspace_dir: str = ".",
        data_dir: str = "novel_data",
        light_llm: LLMClient | None = None,
        min_score: int = QUALITY_MIN_SCORE,
        max_attempts: int = QUALITY_MAX_ATTEMPTS,
    ):
        self.workspace_dir = Path(workspace_dir)
        self.data_dir = self.workspace_dir / data_dir
        self.scores_dir = self.data_dir / "quality_scores"
        self.scores_dir.mkdir(parents=True, exist_ok=True)
        self.chapters_dir = self.data_dir / "chapters"
        self.characters_dir = self.data_dir / "characters"
        self.outline_path = self.data_dir / "outline.json"
        self.memory_path = self.data_dir / "quality_memory.json"
        self.light_llm = light_llm
        self.min_score = min_score
        self.max_attempts = max_attempts

    @property
    def name(self) -> str:
        return "quality_scorer"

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
            timeout_seconds=90,
        )

    @property
    def description(self) -> str:
        return (
            "Evaluate novel chapter quality. Scores chapters on plot coherence, "
            "character consistency, prose quality, core theme execution, and completeness. "
            "Returns a score (0-100), detailed feedback, identified issues, "
            "and the best paragraph for memory storage. "
            "Supports re-evaluation with previous feedback for iterative improvement."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["evaluate", "list_scores", "get_stats"],
                    "description": "操作类型：evaluate（评分）、list_scores（列出所有评分）、get_stats（统计摘要）",
                },
                "chapter_id": {
                    "type": "string",
                    "description": "章节 ID。evaluate 操作必填。",
                },
                "previous_feedback": {
                    "type": "string",
                    "description": "上一轮评估的反馈（用于重新评分时检查是否已改进）",
                },
            },
            "required": ["action"],
        }

    def _build_context(self, chapter: Chapter) -> str:
        parts = []

        if self.outline_path.exists():
            try:
                outline = json.loads(self.outline_path.read_text(encoding="utf-8"))
                parts.append(f"**类型**: {outline.get('genre', '未知')}")
                parts.append(f"**前提**: {outline.get('premise', '未设定')}")
                parts.append(f"**结局目标**: {outline.get('ending_goal', '未设定')}")
                arcs_info = []
                for act in outline.get("acts", []):
                    for arc in act.get("arcs", []):
                        arcs_info.append(
                            f"  - {arc.get('name', '?')} [{arc.get('status', '?')}]: "
                            f"{arc.get('description', '')[:100]}"
                        )
                if arcs_info:
                    parts.append("**故事弧**:\n" + "\n".join(arcs_info))
            except Exception:
                pass

        if self.characters_dir.exists():
            chars = []
            for cf in sorted(self.characters_dir.glob("*.json")):
                try:
                    data = json.loads(cf.read_text(encoding="utf-8"))
                    chars.append(
                        f"  - {data.get('name', '?')} [{data.get('role', '?')}]: "
                        f"{data.get('description', '')[:80]}"
                    )
                except Exception:
                    continue
            if chars:
                parts.append("**人物设定**:\n" + "\n".join(chars))

        return "\n".join(parts) if parts else "暂无已有设定"

    def _load_score(self, chapter_id: str) -> ChapterScore | None:
        path = self.scores_dir / f"{chapter_id}.json"
        if not path.exists():
            return None
        try:
            return ChapterScore(**json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            return None

    def _save_score(self, score: ChapterScore) -> None:
        path = self.scores_dir / f"{score.chapter_id}.json"
        path.write_text(score.model_dump_json(indent=2), encoding="utf-8")

    def _load_memory_store(self) -> QualityMemoryStore:
        if self.memory_path.exists():
            try:
                return QualityMemoryStore(
                    **json.loads(self.memory_path.read_text(encoding="utf-8"))
                )
            except Exception:
                pass
        return QualityMemoryStore()

    def _save_memory_store(self, store: QualityMemoryStore) -> None:
        self.memory_path.write_text(store.model_dump_json(indent=2), encoding="utf-8")

    def _load_chapter(self, chapter_id: str) -> Chapter | None:
        path = self.chapters_dir / f"chapter_{chapter_id}.json"
        if not path.exists():
            return None
        try:
            return Chapter.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            return None

    def _count_previous_attempts(self, chapter_id: str) -> int:
        pattern = re.compile(rf"^{re.escape(chapter_id)}_attempt_(\d+)\.json$")
        max_attempt = 1
        for p in self.scores_dir.glob("*.json"):
            m = pattern.match(p.name)
            if m:
                max_attempt = max(max_attempt, int(m.group(1)))
        existing = self._load_score(chapter_id)
        if existing:
            max_attempt = max(max_attempt, existing.attempt)
        return max_attempt

    async def execute(
        self,
        action: str,
        chapter_id: str | None = None,
        previous_feedback: str | None = None,
    ) -> ToolResult:
        try:
            if action == "evaluate":
                return await self._evaluate(chapter_id, previous_feedback)
            elif action == "list_scores":
                return await self._list_scores()
            elif action == "get_stats":
                return await self._get_stats()
            else:
                return ToolResult(success=False, content="", error=f"Unknown action: {action}")
        except Exception as e:
            logger.exception("QualityScorerTool error")
            return ToolResult(success=False, content="", error=str(e))

    async def _evaluate(
        self, chapter_id: str | None, previous_feedback: str | None
    ) -> ToolResult:
        if not chapter_id:
            return ToolResult(success=False, content="", error="chapter_id is required")
        if self.light_llm is None:
            return ToolResult(
                success=False,
                content="",
                error="评分模型未配置，请设置 light_model",
            )

        chapter = self._load_chapter(chapter_id)
        if chapter is None:
            return ToolResult(success=False, content="", error=f"Chapter not found: {chapter_id}")

        attempt = self._count_previous_attempts(chapter_id) + 1
        context = self._build_context(chapter)

        feedback_section = ""
        if previous_feedback:
            feedback_section = (
                f"\n## 上一轮评估反馈\n{previous_feedback}\n"
                "请在评分时特别关注：上述问题是否已修复。"
            )

        prompt = SCORER_USER_TEMPLATE.format(
            context=context,
            title=chapter.title,
            chapter_number=chapter.chapter_number,
            word_count=chapter.word_count,
            content=chapter.content,
            feedback_section=feedback_section,
        )

        messages = [
            Message(role="system", content=SCORER_SYSTEM_PROMPT),
            Message(role="user", content=prompt),
        ]

        try:
            response = await self.light_llm.generate(messages=messages)
            parsed = _extract_json(response.content)
            if parsed is None:
                return ToolResult(
                    success=False,
                    content="",
                    error=f"评分模型返回格式异常: {response.content[:300]}",
                )

            dims_raw = parsed.get("dimensions", {})
            dimensions = DimensionScores(
                plot_coherence=int(dims_raw.get("plot_coherence", 0)),
                character_consistency=int(dims_raw.get("character_consistency", 0)),
                prose_quality=int(dims_raw.get("prose_quality", 0)),
                core_theme=int(dims_raw.get("core_theme", 0)),
                completeness=int(dims_raw.get("completeness", 0)),
            )

            total = int(parsed.get("total_score", 0))
            if total == 0:
                total = sum([
                    dimensions.plot_coherence,
                    dimensions.character_consistency,
                    dimensions.prose_quality,
                    dimensions.core_theme,
                    dimensions.completeness,
                ])

            score = ChapterScore(
                chapter_id=chapter_id,
                chapter_number=chapter.chapter_number,
                title=chapter.title,
                total_score=total,
                dimensions=dimensions,
                summary=parsed.get("summary", "")[:200],
                issues=parsed.get("issues", []),
                verdict=parsed.get("verdict", "PASS" if total >= self.min_score else "FAIL"),
                attempt=attempt,
                scored_at=datetime.now().isoformat(),
            )

            best_paragraph = parsed.get("best_paragraph", "")
            techniques = parsed.get("writing_techniques", [])

            self._save_score(score)

            if total >= self.min_score and best_paragraph:
                exemplar = ChapterExemplar(
                    chapter_id=chapter_id,
                    chapter_number=chapter.chapter_number,
                    title=chapter.title,
                    score=total,
                    dimensions=dimensions,
                    summary=score.summary,
                    best_paragraph=best_paragraph[:500],
                    writing_techniques=techniques[:10],
                    stored_at=datetime.now().isoformat(),
                )
                store = self._load_memory_store()
                store.add_exemplar(exemplar)
                self._save_memory_store(store)
                __import__("novel.models.quality", fromlist=["ChapterExemplar"])

            result = (
                f"评分结果 (第 {attempt} 次): {total}/100 [{score.verdict}]\n"
            )
            result += f"  情节连贯性: {dimensions.plot_coherence}/20\n"
            result += f"  人物一致性: {dimensions.character_consistency}/20\n"
            result += f"  文笔质量: {dimensions.prose_quality}/20\n"
            result += f"  核心主题: {dimensions.core_theme}/20\n"
            result += f"  完成度: {dimensions.completeness}/20\n"
            if score.summary:
                result += f"\n评价: {score.summary}\n"
            if score.issues:
                result += f"\n问题:\n"
                for issue in score.issues:
                    result += f"  - {issue}\n"

            if score.verdict == "FAIL":
                threshold = self.min_score - (attempt - 1) * QUALITY_THRESHOLD_STEP
                threshold = max(threshold, 50)
                if attempt >= self.max_attempts:
                    result += (
                        f"\n已达最大重试次数({self.max_attempts})，请接受当前版本或手动修改。"
                    )
                else:
                    result += (
                        f"\n分数未达标(需要>{threshold}分)，建议根据以上问题进行修改后重新评分。"
                    )

            return ToolResult(success=True, content=result)

        except Exception as e:
            return ToolResult(
                success=False, content="", error=f"评分过程出错: {str(e)}"
            )

    async def _list_scores(self) -> ToolResult:
        scores = []
        for sf in sorted(self.scores_dir.glob("*.json")):
            try:
                s = ChapterScore(**json.loads(sf.read_text(encoding="utf-8")))
                scores.append(s)
            except Exception:
                continue

        if not scores:
            return ToolResult(success=True, content="暂无评分记录。")

        lines = [f"评分记录 ({len(scores)} 条):"]
        for s in sorted(scores, key=lambda x: x.scored_at, reverse=True):
            lines.append(
                f"  第{s.chapter_number}章《{s.title}》: {s.total_score}/100 "
                f"[{s.verdict}] (第{s.attempt}次评分) - {s.scored_at[:19]}"
            )
        return ToolResult(success=True, content="\n".join(lines))

    async def _get_stats(self) -> ToolResult:
        store = self._load_memory_store()
        scores = []
        for sf in sorted(self.scores_dir.glob("*.json")):
            try:
                scores.append(
                    ChapterScore(**json.loads(sf.read_text(encoding="utf-8")))
                )
            except Exception:
                continue

        lines = ["=== 小说质量统计 ==="]
        lines.append(f"高分范例数: {len(store.exemplars)}")
        lines.append(f"平均分: {store.average_score:.1f}")
        lines.append(f"最高分章节: {store.best_chapter_id} ({store.best_score}分)")
        lines.append(f"评分记录数: {len(scores)}")

        if len(scores) >= 2:
            sorted_scores = sorted(scores, key=lambda x: x.scored_at)
            trend = []
            for s in sorted_scores[-10:]:
                trend.append(f"  第{s.chapter_number}章: {s.total_score}分 [{s.verdict}]")
            if trend:
                lines.append("\n近期评分走势:")
                lines.extend(trend)

        return ToolResult(success=True, content="\n".join(lines))


from novel.models.quality import ChapterExemplar
