from agent.tools.file import EditTool, ReadTool, WriteTool

from novel.tools.chapter import ChapterTool
from novel.tools.character import CharacterTool
from novel.tools.image_generation import ImageGenerationTool
from novel.tools.novel_memory import NovelMemoryTool
from novel.tools.outline import OutlineTool
from novel.tools.quality_memory import QualityMemoryTool
from novel.tools.quality_scorer import QualityScorerTool
from novel.tools.world import WorldBuildingTool


def build_novel_tools(
    workspace_dir: str,
    data_dir: str,
    api_key: str | None = None,
    api_base: str | None = None,
    light_llm: object = None,
) -> list:
    tools = [
        ChapterTool(workspace_dir=workspace_dir, data_dir=data_dir),
        CharacterTool(workspace_dir=workspace_dir, data_dir=data_dir),
        OutlineTool(workspace_dir=workspace_dir, data_dir=data_dir),
        WorldBuildingTool(workspace_dir=workspace_dir, data_dir=data_dir),
        NovelMemoryTool(workspace_dir=workspace_dir, data_dir=data_dir),
        QualityMemoryTool(workspace_dir=workspace_dir, data_dir=data_dir),
        ReadTool(workspace_dir=workspace_dir),
        WriteTool(workspace_dir=workspace_dir),
        EditTool(workspace_dir=workspace_dir),
    ]
    if api_key:
        tools.append(ImageGenerationTool(workspace_dir=workspace_dir, data_dir=data_dir, api_key=api_key, api_base=api_base))
    if light_llm is not None:
        tools.append(QualityScorerTool(workspace_dir=workspace_dir, data_dir=data_dir, light_llm=light_llm))
    return tools