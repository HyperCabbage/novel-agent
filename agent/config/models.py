"""配置数据模型。

配置层只描述用户可配置的选项，不负责创建大模型客户端、工具或智能体。
这样命令行、测试和脚本可以用同一份配置模型组装不同运行形态。
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from agent.core.retry import RetryConfig
from agent.core.types import LLMProvider
from agent.policy.config import PolicyConfig, ToolResultConfig

from .defaults import (
    DEFAULT_ANTHROPIC_MAX_TOKENS,
    DEFAULT_API_BASE,
    DEFAULT_MAX_STEPS,
    DEFAULT_MODEL,
    DEFAULT_PROVIDER,
    DEFAULT_SESSIONS_DIR,
    DEFAULT_STREAMING_DISPLAY_MODE,
    DEFAULT_STREAMING_ENABLED,
    DEFAULT_STREAMING_FALLBACK,
    DEFAULT_WORKSPACE_DIR,
    SYSTEM_PROMPT_FILENAME,
)


class StreamingConfig(BaseModel):
    """流式输出配置。"""

    enabled: bool = DEFAULT_STREAMING_ENABLED
    fallback_to_non_streaming: bool = DEFAULT_STREAMING_FALLBACK
    display_mode: Literal["auto", "always", "never"] = DEFAULT_STREAMING_DISPLAY_MODE


class LLMConfig(BaseModel):
    """大模型提供商和模型配置。"""

    api_key: str
    api_base: str = DEFAULT_API_BASE
    model: str = DEFAULT_MODEL
    provider: LLMProvider = LLMProvider(DEFAULT_PROVIDER)
    max_tokens: int = DEFAULT_ANTHROPIC_MAX_TOKENS
    context_window_tokens: int | None = None
    retry: RetryConfig = Field(default_factory=RetryConfig)


class AgentConfig(BaseModel):
    """智能体主循环配置。"""

    max_steps: int = DEFAULT_MAX_STEPS
    workspace_dir: str = DEFAULT_WORKSPACE_DIR
    system_prompt_path: str = SYSTEM_PROMPT_FILENAME


class ToolGroupConfig(BaseModel):
    """单个工具分组的配置。"""

    enabled: bool = True
    allow_outside_workspace: bool = False
    require_approval: bool = False


class GroupedToolsConfig(BaseModel):
    """按组控制的工具配置。"""

    filesystem: ToolGroupConfig = Field(
        default_factory=lambda: ToolGroupConfig(enabled=True)
    )
    shell: ToolGroupConfig = Field(
        default_factory=lambda: ToolGroupConfig(enabled=True, require_approval=True)
    )
    memory: ToolGroupConfig = Field(
        default_factory=lambda: ToolGroupConfig(enabled=True)
    )
    skills: ToolGroupConfig = Field(
        default_factory=lambda: ToolGroupConfig(enabled=True)
    )
    mcp: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=False))
    git: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=False))
    web: ToolGroupConfig = Field(default_factory=lambda: ToolGroupConfig(enabled=False))


class ToolsConfig(BaseModel):
    """智能体工具开关配置。"""

    grouped: GroupedToolsConfig = Field(default_factory=GroupedToolsConfig)


class PathsConfig(BaseModel):
    """Sprite 命令行管理的运行时文件位置。"""

    memory_file: str | None = None
    log_dir: str | None = None
    history_file: str | None = None
    sessions_dir: str = str(DEFAULT_SESSIONS_DIR)


class PolicyConfigContainer(BaseModel):
    """策略引擎配置容器。"""

    policy: PolicyConfig = Field(default_factory=PolicyConfig)
    tool_results: ToolResultConfig = Field(default_factory=ToolResultConfig)


class Config(BaseModel):
    """完整应用配置。"""

    llm: LLMConfig
    agent: AgentConfig
    tools: ToolsConfig
    paths: PathsConfig = Field(default_factory=PathsConfig)
    policy_config: PolicyConfigContainer = Field(default_factory=PolicyConfigContainer)
    streaming: StreamingConfig = Field(default_factory=StreamingConfig)
    home_dir: str | None = None

    @classmethod
    def load(cls) -> "Config":
        """从默认搜索路径加载配置。"""
        from .loader import load_config

        loaded = load_config()
        return cls(**loaded.model_dump())

    @classmethod
    def from_yaml(cls, config_path: str | Path) -> "Config":
        """从 YAML 文件加载配置。"""
        from .loader import load_config_from_yaml

        loaded = load_config_from_yaml(config_path)
        return cls(**loaded.model_dump())

    @staticmethod
    def get_package_dir() -> Path:
        """返回包内配置目录。"""
        from .loader import get_package_config_dir

        return get_package_config_dir()

    @classmethod
    def find_config_file(cls, filename: str) -> Path | None:
        """按配置搜索顺序查找配置文件。"""
        from .loader import find_config_file

        return find_config_file(filename)

    @classmethod
    def get_default_config_path(cls) -> Path:
        """返回默认配置路径。"""
        from .loader import get_default_config_path

        return get_default_config_path()
