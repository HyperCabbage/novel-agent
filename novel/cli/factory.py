from __future__ import annotations

from pathlib import Path

from agent.agent import Agent
from agent.llm import LLMClient
from agent.log import StructuredLogger
from agent.core.retry import RetryConfig

from novel.config.models import NovelConfig
from novel.tools import (
    ChapterTool,
    CharacterTool,
    ImageGenerationTool,
    NovelMemoryTool,
    OutlineTool,
    QualityMemoryTool,
    QualityScorerTool,
    WorldBuildingTool,
)
from novel.utils.rate_limiter import (
    RateLimitConfig,
    RateLimiter,
    set_rate_limiter,
)

CREATE_RATE_LIMIT = RateLimitConfig(
    requests_per_minute=8,
    requests_per_second=0.8,
    min_interval=2.0,
    burst_limit=3,
    burst_window=8.0,
)

CONTINUE_RATE_LIMIT = RateLimitConfig(
    requests_per_minute=1,
    requests_per_second=0.1,
    min_interval=30.0,
    burst_limit=1,
    burst_window=120.0,
)

REVISE_RATE_LIMIT = RateLimitConfig(
    requests_per_minute=8,
    requests_per_second=0.8,
    min_interval=2.0,
    burst_limit=3,
    burst_window=8.0,
)


def setup_rate_limiter(config: RateLimitConfig) -> RateLimiter:
    return set_rate_limiter(config)


def create_llm_client(config: NovelConfig, rate_limiter: RateLimiter | None = None, retry_config: RetryConfig | None = None) -> LLMClient:
    llm_config = config.to_llm_config()
    return LLMClient(
        api_key=llm_config.api_key,
        api_base=llm_config.api_base,
        model=llm_config.model,
        provider=llm_config.provider.value,
        max_tokens=llm_config.max_tokens,
        rate_limiter=rate_limiter,
        retry_config=retry_config,
    )


def create_light_llm(config: NovelConfig, rate_limiter: RateLimiter | None = None) -> LLMClient | None:
    light_model = getattr(config.llm, "light_model", None)
    if not light_model:
        return None
    llm_config = config.to_llm_config()
    return LLMClient(
        api_key=llm_config.api_key,
        api_base=llm_config.api_base,
        model=light_model,
        provider=llm_config.provider.value,
        max_tokens=llm_config.max_tokens,
        rate_limiter=rate_limiter,
    )


def build_novel_tools(
    workspace_dir: str,
    data_dir: str,
    api_key: str | None = None,
    api_base: str | None = None,
    light_llm: object = None,
) -> list:
    from agent.tools.file import EditTool, ReadTool, WriteTool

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
        tools.append(
            ImageGenerationTool(
                workspace_dir=workspace_dir,
                data_dir=data_dir,
                api_key=api_key,
                api_base=api_base,
            )
        )
    if light_llm is not None:
        tools.append(
            QualityScorerTool(
                workspace_dir=workspace_dir,
                data_dir=data_dir,
                light_llm=light_llm,
            )
        )
    return tools


def build_agent(
    llm_client: LLMClient,
    system_prompt: str,
    tools: list,
    workspace_dir: str,
    max_steps: int,
    logs_dir: Path | None = None,
) -> Agent:
    agent = Agent(
        llm_client=llm_client,
        system_prompt=system_prompt,
        tools=tools,
        max_steps=max_steps,
        workspace_dir=workspace_dir,
        logger=StructuredLogger(log_dir=logs_dir),
    )
    agent.set_approval_mode("never")
    return agent


def ensure_workspace(title: str) -> tuple[str, Path]:
    safe_title = "".join(c if c not in r'\<>:"/\|?*' else "_" for c in title)
    novels_root = Path("novels")
    workspace_dir = str(novels_root / safe_title)
    ws_path = Path(workspace_dir)

    old_nested = ws_path / ws_path.name
    if old_nested.exists():
        import shutil
        shutil.rmtree(old_nested, ignore_errors=True)

    ws_path.mkdir(parents=True, exist_ok=True)
    return workspace_dir, ws_path


def load_novel_title(workspace_dir: str, novel_data_dir: str) -> str:
    import json as _json

    ws_path = Path(workspace_dir)
    meta_path = ws_path / novel_data_dir / "novel_meta.json"
    if meta_path.exists():
        try:
            meta = _json.loads(meta_path.read_text(encoding="utf-8"))
            title = meta.get("novel_title", "")
            if title and title != "未命名小说":
                return title
        except Exception:
            pass

    info_path = ws_path / "novel_info.txt"
    if info_path.exists():
        content = info_path.read_text(encoding="utf-8").strip()
        for line in content.split("\n"):
            line = line.strip()
            if line.startswith("书名："):
                return line.replace("书名：", "")
    return "未命名小说"


def save_agent_response(workspace_dir: str, agent: Agent) -> str:
    history = agent.get_history()
    last_text = ""
    for msg in reversed(history):
        if msg.role == "assistant" and msg.content:
            last_text = msg.content[:2000]
            break
    if last_text:
        (Path(workspace_dir) / "_agent_last_response.txt").write_text(last_text, encoding="utf-8")
    return last_text


class InputError(Exception):
    pass


def validate_config_path(config_path: str) -> None:
    p = Path(config_path)
    if not p.exists():
        raise InputError(f"配置文件不存在: {config_path}\n请确认路径正确，或使用 --config 指定正确的配置文件。")
    if not p.is_file():
        raise InputError(f"配置文件不是文件: {config_path}")


def validate_prompt_file(prompt_file: str) -> None:
    p = Path(prompt_file)
    if not p.exists():
        raise InputError(f"提示词文件不存在: {prompt_file}\n请确认文件路径正确。")
    if not p.is_file():
        raise InputError(f"提示词路径不是文件: {prompt_file}")


def validate_workspace_dir(workspace_dir: str, novel_data_dir: str = "novel_data") -> None:
    p = Path(workspace_dir)
    if not p.exists():
        raise InputError(
            f"工作目录不存在: {workspace_dir}\n"
            f"请确认 --workspace 路径正确，且该目录是由 'create' 命令创建的小说目录。"
        )
    if not p.is_dir():
        raise InputError(f"工作目录不是目录: {workspace_dir}")
    novel_data = p / novel_data_dir
    if not novel_data.exists():
        raise InputError(
            f"工作目录不是有效的小说目录（缺少 {novel_data_dir}/ 子目录）: {workspace_dir}\n"
            f"请确认 --workspace 指向由 'create' 命令创建的小说目录。"
        )


def validate_create_args(
    config_path: str,
    title: str | None,
    prompt_file: str | None,
) -> None:
    validate_config_path(config_path)
    if prompt_file:
        validate_prompt_file(prompt_file)
    if title is not None and not title.strip():
        raise InputError("标题不能为空，请提供非空的小说标题。")


def validate_continue_args(config_path: str, workspace: str | None, workspace_dir: str) -> None:
    validate_config_path(config_path)
    if workspace:
        validate_workspace_dir(workspace)
    else:
        validate_workspace_dir(workspace_dir)


def validate_revise_args(config_path: str, workspace: str | None, workspace_dir: str, chapter: int | None) -> None:
    validate_config_path(config_path)
    if workspace:
        validate_workspace_dir(workspace)
    else:
        validate_workspace_dir(workspace_dir)
    if chapter is not None and chapter <= 0:
        raise InputError(f"章节编号必须为正整数，当前值: {chapter}。")


def is_valid_novel_workspace(workspace: Path, novel_data_dir: str = "novel_data") -> bool:
    return (workspace / novel_data_dir).exists()


def load_novel_meta(workspace: Path, novel_data_dir: str) -> dict:
    import json as _json
    meta_path = workspace / novel_data_dir / "novel_meta.json"
    if meta_path.exists():
        try:
            return _json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}