from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from agent.config.models import (
    AgentConfig,
    LLMConfig,
    PathsConfig,
    PolicyConfigContainer,
    StreamingConfig,
    ToolGroupConfig,
)
from agent.config.defaults import (
    DEFAULT_MAX_STEPS,
    DEFAULT_WORKSPACE_DIR,
)


class NovelLLMConfig(LLMConfig):
    main_model: str = "claude-sonnet"
    outline_model: str = "claude-sonnet"
    revision_model: str = "claude-haiku"
    image_model: str = "cogview-4-plus"
    image_api_key: str | None = None
    light_model: str = "claude-haiku"  # 消耗token多的轻量工作用这个模型


class NovelAgentConfig(AgentConfig):
    genre: str = "fantasy"
    target_word_count: int = 100000
    chapter_target: int = 50
    novel_data_dir: str = "novel_data"


class NovelGroupedToolsConfig(BaseModel):
    chapter: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=True))
    character: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=True))
    outline: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=True))
    world: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=True))
    novel_memory: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=True))
    image_generation: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=True))


class NovelToolsConfig(BaseModel):
    novel: NovelGroupedToolsConfig = Field(default_factory=NovelGroupedToolsConfig)


class NovelConfig(BaseModel):
    llm: NovelLLMConfig
    agent: NovelAgentConfig = Field(default_factory=NovelAgentConfig)
    tools: NovelToolsConfig = Field(default_factory=NovelToolsConfig)
    paths: PathsConfig = Field(default_factory=PathsConfig)
    policy_config: PolicyConfigContainer = Field(default_factory=PolicyConfigContainer)
    streaming: StreamingConfig = Field(default_factory=StreamingConfig)

    @classmethod
    def from_yaml(cls, config_path: str) -> NovelConfig:
        import yaml
        import os

        with open(config_path, encoding="utf-8") as f:
            content = f.read()

        def replace_env(match):
            import re
            return os.environ.get(match.group(1), "")

        content = __import__("re").sub(r"\$\{(\w+)\}", lambda m: os.environ.get(m.group(1), ""), content)
        data = yaml.safe_load(content)
        return cls(**data)

    def to_llm_config(self) -> LLMConfig:
        return LLMConfig(
            api_key=self.llm.api_key,
            api_base=self.llm.api_base,
            model=self.llm.model,
            provider=self.llm.provider,
            max_tokens=self.llm.max_tokens,
        )
