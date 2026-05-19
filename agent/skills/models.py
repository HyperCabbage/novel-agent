"""技能数据模型。

技能模块负责解析和加载技能资源；技能工具再把它包装成智能体工具。
"""

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class Skill(BaseModel):
    """一项可被按需加载的技能。"""

    name: str
    description: str
    content: str = ""
    license: str | None = None
    allowed_tools: list[str] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    skill_path: Path | None = None

    def to_prompt(self) -> str:
        """转换为可注入模型上下文的提示词文本。"""
        skill_root = str(self.skill_path.parent) if self.skill_path else "unknown"

        return f"""
# Skill: {self.name}

{self.description}

**Skill Root Directory:** `{skill_root}`

All files and references in this skill are relative to this directory.

---

{self.content}
"""
