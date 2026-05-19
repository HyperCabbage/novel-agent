"""技能加载能力。

该模块只负责发现、解析和处理 skill 文件路径，不直接实现 Agent 工具协议。
"""

import re
import logging
from pathlib import Path

import yaml

from agent.config.defaults import DEFAULT_SKILLS_DIR

from .models import Skill

logger = logging.getLogger(__name__)


class SkillLoader:
    """从目录中发现和加载 SKILL.md 文件。"""

    def __init__(
        self,
        skills_dir: str | Path | None = None,
        bundled_skills_dir: str | Path | None = None,
    ):
        """初始化技能根目录。"""
        self.skills_dir = Path(skills_dir) if skills_dir is not None else Path(DEFAULT_SKILLS_DIR)
        self.bundled_skills_dir = Path(bundled_skills_dir) if bundled_skills_dir is not None else None
        self.loaded_skills: dict[str, Skill] = {}

    @classmethod
    def with_bundled_skills(cls, skills_dir: str | Path | None = None) -> "SkillLoader":
        """创建同时扫描用户目录和包内置技能的加载器。"""
        return cls(skills_dir=skills_dir, bundled_skills_dir=Path(__file__).parent)

    def load_skill(self, skill_path: Path) -> Skill | None:
        """加载单个 SKILL.md 文件。"""
        try:
            content = skill_path.read_text(encoding="utf-8")
            frontmatter_match = re.match(r"^---\n(.*?)\n---\n(.*)$", content, re.DOTALL)

            if not frontmatter_match:
                logger.warning("%s missing YAML frontmatter", skill_path)
                return None

            frontmatter_text = frontmatter_match.group(1)
            skill_content = frontmatter_match.group(2).strip()

            try:
                frontmatter = yaml.safe_load(frontmatter_text)
            except yaml.YAMLError as exc:
                logger.warning("Failed to parse YAML frontmatter in %s: %s", skill_path, exc)
                return None

            if not frontmatter or "name" not in frontmatter or "description" not in frontmatter:
                logger.warning("%s missing required fields (name or description)", skill_path)
                return None

            skill_dir = skill_path.parent
            # 将技能中的相对资源路径改写为绝对路径，避免智能体工作目录变化后找不到脚本。
            processed_content = self._process_skill_paths(skill_content, skill_dir)

            return Skill(
                name=frontmatter["name"],
                description=frontmatter["description"],
                content=processed_content,
                license=frontmatter.get("license"),
                allowed_tools=frontmatter.get("allowed-tools"),
                metadata=frontmatter.get("metadata") or {},
                skill_path=skill_path,
            )

        except Exception as exc:
            logger.warning("Failed to load skill (%s): %s", skill_path, exc)
            return None

    def load_skill_metadata(self, skill_path: Path) -> Skill | None:
        """只加载技能头部元数据，不读取正文到内存。"""
        try:
            content = skill_path.read_text(encoding="utf-8")
            frontmatter_match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)

            if not frontmatter_match:
                logger.warning("%s missing YAML frontmatter", skill_path)
                return None

            try:
                frontmatter = yaml.safe_load(frontmatter_match.group(1))
            except yaml.YAMLError as exc:
                logger.warning("Failed to parse YAML frontmatter in %s: %s", skill_path, exc)
                return None

            if not frontmatter or "name" not in frontmatter or "description" not in frontmatter:
                logger.warning("%s missing required fields (name or description)", skill_path)
                return None

            return Skill(
                name=frontmatter["name"],
                description=frontmatter["description"],
                license=frontmatter.get("license"),
                allowed_tools=frontmatter.get("allowed-tools"),
                metadata=frontmatter.get("metadata") or {},
                skill_path=skill_path,
            )
        except Exception as exc:
            logger.warning("Failed to load skill metadata (%s): %s", skill_path, exc)
            return None

    def _process_skill_paths(self, content: str, skill_dir: Path) -> str:
        """处理技能内容中的相对路径。"""

        def replace_dir_path(match):
            prefix = match.group(1)
            rel_path = match.group(2)

            abs_path = skill_dir / rel_path
            if abs_path.exists():
                return f"{prefix}{abs_path}"
            return match.group(0)

        pattern_dirs = r"(python\s+|`)((?:scripts|references|assets)/[^\s`\)]+)"
        content = re.sub(pattern_dirs, replace_dir_path, content)

        def replace_doc_path(match):
            prefix = match.group(1)
            filename = match.group(2)
            suffix = match.group(3)

            abs_path = skill_dir / filename
            if abs_path.exists():
                return f"{prefix} `{abs_path}` (use read_file to access){suffix}"
            return match.group(0)

        pattern_docs = r"(see|read|refer to|check)\s+([a-zA-Z0-9_-]+\.(?:md|txt|json|yaml))([.,;\s])"
        content = re.sub(pattern_docs, replace_doc_path, content, flags=re.IGNORECASE)

        def replace_markdown_link(match):
            prefix = match.group(1) if match.group(1) else ""
            link_text = match.group(2)
            filepath = match.group(3)

            clean_path = filepath[2:] if filepath.startswith("./") else filepath
            abs_path = skill_dir / clean_path
            if abs_path.exists():
                return f"{prefix}[{link_text}](`{abs_path}`) (use read_file to access)"
            return match.group(0)

        pattern_markdown = (
            r"(?:(Read|See|Check|Refer to|Load|View)\s+)?\[(`?[^`\]]+`?)\]\(((?:\./)?[^)]+\.(?:md|txt|json|yaml|js|py|html))\)"
        )
        content = re.sub(pattern_markdown, replace_markdown_link, content, flags=re.IGNORECASE)

        return content

    def discover_skills(self) -> list[Skill]:
        """发现目录下所有 SKILL.md，只加载元数据。"""
        skills = []

        for root in self._iter_skill_roots():
            if not root.exists():
                logger.debug("Skills directory does not exist: %s", root)
                continue

            for skill_file in root.rglob("SKILL.md"):
                skill = self.load_skill_metadata(skill_file)
                if skill:
                    skills.append(skill)
                    self.loaded_skills[skill.name] = skill

        return skills

    def get_skill(self, name: str) -> Skill | None:
        """按名称获取技能，按需加载完整正文。"""
        skill = self.loaded_skills.get(name)
        if not skill:
            return None
        if skill.content:
            return skill
        if not skill.skill_path:
            return None
        full_skill = self.load_skill(skill.skill_path)
        if full_skill:
            self.loaded_skills[name] = full_skill
        return full_skill

    def list_skills(self) -> list[str]:
        """列出已经加载的技能名称。"""
        return list(self.loaded_skills.keys())

    def get_skills_metadata_prompt(self) -> str:
        """生成只包含技能名称和描述的元数据提示词。"""
        if not self.loaded_skills:
            return ""

        prompt_parts = ["## Available Skills\n"]
        prompt_parts.append("You have access to specialized skills. Each skill provides expert guidance for specific tasks.\n")
        prompt_parts.append("Load a skill's full content using the appropriate skill tool when needed.\n")

        for skill in self.loaded_skills.values():
            prompt_parts.append(f"- `{skill.name}`: {skill.description}")

        return "\n".join(prompt_parts)

    def get_available_skills_summary(self) -> str:
        """返回可用技能的短列表，用于技能读取失败时辅助纠错。"""
        if not self.loaded_skills:
            return "No skills discovered."
        return "\n".join(f"- {skill.name}: {skill.description}" for skill in self.loaded_skills.values())

    def _iter_skill_roots(self) -> list[Path]:
        roots: list[Path] = []
        if self.bundled_skills_dir:
            roots.append(self.bundled_skills_dir)
        roots.append(self.skills_dir)
        return roots
