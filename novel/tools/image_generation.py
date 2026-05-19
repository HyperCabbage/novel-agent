from __future__ import annotations

import json
import base64
from pathlib import Path
from typing import Any, Literal

from agent.core.interfaces import Tool, ToolResult
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource


class ImageGenerationTool(Tool):
    """图片生成工具（支持智谱 CogView）。"""

    def __init__(self, workspace_dir: str = ".", data_dir: str = "novel_data", api_key: str | None = None, api_base: str | None = None):
        self.workspace_dir = Path(workspace_dir)
        self.data_dir = self.workspace_dir / data_dir / "images"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.api_key = api_key
        self.api_base = api_base or "https://open.bigmodel.cn/api/paas/v4"
        self._http_client = None

    @property
    def name(self) -> str:
        return "image_generation"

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
            timeout_seconds=120,
        )

    @property
    def description(self) -> str:
        return (
            "为小说关键情节生成插图（智谱 CogView）。"
            "支持多种风格（写实、卡通、插画等），图片自动保存到 novel_data/images/。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["generate", "list"],
                    "description": "操作类型：generate（生成图片）或 list（列出已生成图片）",
                },
                "prompt": {
                    "type": "string",
                    "description": "图片描述，尽量详细（场景、人物、氛围等）",
                },
                "style": {
                    "type": "string",
                    "enum": ["realistic", "cartoon", "illustration", "anime", "watercolor", "photography"],
                    "description": "图片风格，默认 illustration",
                },
                "chapter_id": {
                    "type": "string",
                    "description": "关联的章节 ID（可选，用于分组）",
                },
                "image_name": {
                    "type": "string",
                    "description": "图片文件名（不含扩展名，可选）",
                },
            },
            "required": ["action"],
        }

    async def execute(
        self,
        action: str,
        prompt: str | None = None,
        style: str = "illustration",
        chapter_id: str | None = None,
        image_name: str | None = None,
    ) -> ToolResult:
        try:
            if action == "generate":
                return await self._generate_image(
                    prompt=prompt,
                    style=style,
                    chapter_id=chapter_id,
                    image_name=image_name,
                )
            elif action == "list":
                return await self._list_images(chapter_id=chapter_id)
            else:
                return ToolResult(success=False, content="", error=f"Unknown action: {action}")
        except Exception as e:
            return ToolResult(success=False, content="", error=f"图片生成失败: {str(e)}")

    async def _generate_image(
        self,
        prompt: str | None,
        style: str,
        chapter_id: str | None,
        image_name: str | None,
    ) -> ToolResult:
        if not prompt:
            return ToolResult(success=False, content="", error="prompt 是必填参数")

        if not self.api_key:
            return ToolResult(
                success=False,
                content="",
                error="未配置智谱 API Key，请在配置文件中设置 llm.api_key",
            )

        import httpx

        if not self._http_client:
            self._http_client = httpx.AsyncClient(timeout=120.0)

        style_prompts = {
            "realistic": "写实风格，真实感，高分辨率，摄影质感",
            "cartoon": "卡通风格，Q版，可爱，明亮色彩",
            "illustration": "插画风格，细腻，艺术感，手绘质感",
            "anime": "动漫风格，日式漫画，精致线条",
            "watercolor": "水彩风格，柔和，透明感，晕染",
            "photography": "摄影风格，人像/风景摄影，光影真实",
        }

        full_prompt = f"{prompt}, {style_prompts.get(style, style_prompts['illustration'])}"

        response = await self._http_client.post(
            f"{self.api_base}/images/generations",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": "cogview-4-plus",
                "prompt": full_prompt,
                "size": "1024x1024",
                "n": 1,
            },
        )

        if response.status_code != 200:
            return ToolResult(
                success=False,
                content="",
                error=f"API 返回错误 {response.status_code}: {response.text}",
            )

        result = response.json()
        image_data = result["data"][0]["b64_json"]

        if not image_name:
            from datetime import datetime
            image_name = f"image_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        image_path = self.data_dir / f"{image_name}.png"

        import base64
        image_bytes = base64.b64decode(image_data)
        image_path.write_bytes(image_bytes)

        # 保存元数据
        meta_path = self.data_dir / f"{image_name}.json"
        meta_data = {
            "name": image_name,
            "prompt": prompt,
            "style": style,
            "chapter_id": chapter_id,
            "created_at": datetime.now().isoformat(),
            "path": str(image_path),
        }
        meta_path.write_text(json.dumps(meta_data, ensure_ascii=False, indent=2), encoding="utf-8")

        return ToolResult(
            success=True,
            content=f"图片生成成功！\n路径: {image_path}\n描述: {prompt}",
        )

    async def _list_images(self, chapter_id: str | None) -> ToolResult:
        images = []
        for meta_path in self.data_dir.glob("*.json"):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if chapter_id and meta.get("chapter_id") != chapter_id:
                    continue
                images.append(meta)
            except Exception:
                continue

        if not images:
            return ToolResult(
                success=True,
                content="暂无图片",
            )

        lines = ["已生成图片列表:"]
        for img in sorted(images, key=lambda x: x.get("created_at", ""), reverse=True):
            lines.append(f"- {img.get('name')} ({img.get('style', 'unknown')})")
            lines.append(f"  章节: {img.get('chapter_id', '无')}")
            lines.append(f"  描述: {img.get('prompt', '')[:80]}...")
            lines.append(f"  路径: {img.get('path', '')}")
            lines.append("")

        return ToolResult(success=True, content="\n".join(lines))

