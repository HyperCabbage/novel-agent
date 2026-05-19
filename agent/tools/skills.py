"""技能工具适配器。

SkillLoader 负责能力本体；这里负责把 skill 加载能力暴露成 Agent 可调用工具。
"""

from typing import Any

from agent.core.interfaces import Tool, ToolResult
from agent.skills.loader import SkillLoader
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource


class GetSkillTool(Tool):
    """按名称加载完整技能内容的工具。"""

    def __init__(self, skill_loader: SkillLoader):
        self.skill_loader = skill_loader

    @property
    def name(self) -> str:
        return "get_skill"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.SKILLS,
            risk_level=RiskLevel.READONLY,
            requires_approval=False,
            timeout_seconds=30,
        )

    @property
    def description(self) -> str:
        return "Get complete content and guidance for a specified skill, used for executing specific types of tasks"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "skill_name": {
                    "type": "string",
                    "description": "Name of the skill to retrieve. Leave empty to inspect available skills.",
                }
            },
        }

    async def execute(self, skill_name: str = "") -> ToolResult:
        """读取指定技能的完整内容。"""
        if not skill_name:
            return ToolResult(
                success=False,
                content=self.skill_loader.get_available_skills_summary(),
                error="No skill_name provided. Available skills are listed in content.",
            )

        skill = self.skill_loader.get_skill(skill_name)

        if not skill:
            return ToolResult(
                success=False,
                content=self.skill_loader.get_available_skills_summary(),
                error=f"Skill '{skill_name}' does not exist. Available skills are listed in content.",
            )

        return ToolResult(success=True, content=skill.to_prompt())


def create_skill_tools(
    skills_dir: str | None = None,
    include_bundled: bool | None = None,
) -> tuple[list[Tool], SkillLoader | None]:
    """创建技能工具和对应加载器。"""
    if include_bundled is None:
        include_bundled = skills_dir is None
    loader = SkillLoader.with_bundled_skills(skills_dir) if include_bundled else SkillLoader(skills_dir)
    loader.discover_skills()
    return [GetSkillTool(loader)], loader
