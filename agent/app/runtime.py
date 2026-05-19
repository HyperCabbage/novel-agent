"""Sprite 应用运行时组装逻辑。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agent.agent import Agent
from agent.config import Config
from agent.config.defaults import DEFAULT_MEMORY_FILENAME, USER_STATE_DIR
from agent.core.interfaces import Tool
from agent.core.observable import ObservableContext
from agent.core.recovery_tracker import RecoveryTracker
from agent.llm import LLMClient
from agent.log import StructuredLogger
from agent.policy.engine import Policy
from agent.session.manager import SessionManager
from agent.tools.factory import create_tool_registry
from agent.tools.registry import ToolRegistry


@dataclass
class RuntimePaths:
    """运行时路径上下文。"""

    config_path: Path
    workspace_dir: Path
    memory_file: Path
    log_dir: Path
    history_file: Path
    system_prompt_path: Path
    skills_dir: Path
    sessions_dir: Path


@dataclass
class RuntimeConfigContext:
    """运行时配置上下文。"""

    config: Config
    system_prompt: str


@dataclass
class RuntimeServices:
    """运行时服务集合。"""

    llm_client: LLMClient
    tools: list[Tool]
    tool_registry: ToolRegistry
    policy: Policy
    logger: StructuredLogger
    recovery_tracker: RecoveryTracker
    observable_context: ObservableContext
    agent: Agent
    session_manager: SessionManager | None = None


@dataclass
class RuntimeBundle:
    """一次 Sprite 应用运行组装产出的分层对象集合。"""

    paths: RuntimePaths
    context: RuntimeConfigContext
    services: RuntimeServices


def resolve_config_path(config_path: str | Path | None = None) -> Path:
    """解析应用将要使用的配置文件路径。"""
    if config_path is not None:
        return Path(config_path).expanduser()
    return Config.get_default_config_path()


def load_app_config(config_path: str | Path | None = None) -> tuple[Config, Path]:
    """从显式路径或默认搜索路径加载配置。"""
    resolved_path = resolve_config_path(config_path)
    if config_path is not None:
        return Config.from_yaml(resolved_path), resolved_path
    return Config.load(), resolved_path


def resolve_system_prompt_path(config: Config, config_path: Path) -> Path:
    """解析系统提示词路径。"""
    prompt_path = Path(config.agent.system_prompt_path).expanduser()
    if prompt_path.is_absolute():
        return prompt_path
    return config_path.parent / prompt_path


def _resolve_config_path_value(value: str | Path | None, config_path: Path, fallback: Path) -> Path:
    """解析配置中的路径值。"""
    if value is None:
        return fallback
    path = Path(value).expanduser()
    if path.is_absolute():
        return path.resolve()
    return (config_path.parent / path).resolve()


def apply_runtime_overrides(
    config: Config,
    *,
    workspace_dir: str | Path | None = None,
    max_steps: int | None = None,
    no_file_tools: bool = False,
    no_bash: bool = False,
    no_memory: bool = False,
    no_skills: bool = False,
) -> Config:
    """返回应用覆盖项处理后的配置副本。"""
    from agent.config.models import ToolGroupConfig

    agent_updates = {}

    if workspace_dir is not None:
        agent_updates["workspace_dir"] = str(Path(workspace_dir).expanduser())
    if max_steps is not None:
        agent_updates["max_steps"] = max_steps

    grouped = config.tools.grouped.model_copy(deep=True)

    if no_file_tools:
        grouped.filesystem = ToolGroupConfig(enabled=False)
    if no_bash:
        grouped.shell = ToolGroupConfig(enabled=False)
    if no_memory:
        grouped.memory = ToolGroupConfig(enabled=False)
    if no_skills:
        grouped.skills = ToolGroupConfig(enabled=False)

    return config.model_copy(
        update={
            "agent": config.agent.model_copy(update=agent_updates),
            "tools": config.tools.model_copy(update={"grouped": grouped}),
        }
    )


def build_runtime(
    config_path: str | Path | None = None,
    workspace_dir: str | Path | None = None,
    max_steps: int | None = None,
    no_file_tools: bool = False,
    no_bash: bool = False,
    no_memory: bool = False,
    no_skills: bool = False,
    log_dir: str | Path | None = None,
    recovery_dir: str | Path | None = None,
    session_id: str | None = None,
) -> RuntimeBundle:
    """组装 Sprite 运行时。"""
    loaded_config, resolved_config_path = load_app_config(config_path)
    config = apply_runtime_overrides(
        loaded_config,
        workspace_dir=workspace_dir,
        max_steps=max_steps,
        no_file_tools=no_file_tools,
        no_bash=no_bash,
        no_memory=no_memory,
        no_skills=no_skills,
    )

    resolved_workspace = Path(config.agent.workspace_dir).expanduser().resolve()
    try:
        resolved_workspace.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Could not create workspace directory {resolved_workspace}: {exc}") from exc

    # 解析会话目录
    sessions_dir = _resolve_config_path_value(
        config.paths.sessions_dir,
        resolved_config_path,
        USER_STATE_DIR / "sessions",
    )
    sessions_dir.mkdir(parents=True, exist_ok=True)

    paths = RuntimePaths(
        config_path=resolved_config_path,
        workspace_dir=resolved_workspace,
        memory_file=_resolve_config_path_value(
            config.paths.memory_file,
            resolved_config_path,
            resolved_workspace / DEFAULT_MEMORY_FILENAME,
        ),
        log_dir=_resolve_config_path_value(
            log_dir or config.paths.log_dir,
            resolved_config_path,
            USER_STATE_DIR / "logs",
        ),
        history_file=_resolve_config_path_value(
            config.paths.history_file,
            resolved_config_path,
            USER_STATE_DIR / "history" / "chat_history",
        ),
        system_prompt_path=resolve_system_prompt_path(config, resolved_config_path),
        skills_dir=_resolve_config_path_value(
            Path(config.home_dir).expanduser() / "skills" if config.home_dir else USER_STATE_DIR / "skills",
            resolved_config_path,
            USER_STATE_DIR / "skills",
        ),
        sessions_dir=sessions_dir,
    )

    resolved_recovery_dir = _resolve_config_path_value(
        recovery_dir,
        resolved_config_path,
        USER_STATE_DIR / "recovery",
    )

    if not paths.system_prompt_path.exists():
        raise FileNotFoundError(f"System prompt file does not exist: {paths.system_prompt_path}")
    system_prompt = paths.system_prompt_path.read_text(encoding="utf-8")

    context = RuntimeConfigContext(config=config, system_prompt=system_prompt)

    llm_client = LLMClient(
        api_key=config.llm.api_key,
        provider=config.llm.provider,
        api_base=config.llm.api_base,
        model=config.llm.model,
        max_tokens=config.llm.max_tokens,
        retry_config=config.llm.retry,
    )

    tool_registry = create_tool_registry(
        config=config.tools.grouped,
        workspace_dir=str(paths.workspace_dir),
        memory_file=paths.memory_file,
        skills_dir=str(paths.skills_dir),
    )
    tools = tool_registry.list_tools()

    # 创建会话管理器
    session_manager = SessionManager(base_dir=sessions_dir)

    # 处理会话恢复或创建
    if session_id:
        # 恢复指定会话
        try:
            meta, messages = session_manager.switch_session(session_id)
        except Exception:
            # 会话不存在，创建新会话
            meta = session_manager.create_session(model=config.llm.model)
            messages = []
    else:
        # 获取或创建默认会话
        meta = session_manager.get_or_create_default_session(model=config.llm.model)
        messages = session_manager.load_current_messages()

    # 创建日志器、恢复追踪器和策略
    logger = StructuredLogger(log_dir=paths.log_dir)
    recovery_tracker = RecoveryTracker(recovery_dir=resolved_recovery_dir)
    observable_context = ObservableContext()
    policy = Policy(config.policy_config.policy, workspace_dir=paths.workspace_dir)

    # 创建 Agent
    agent = Agent(
        llm_client=llm_client,
        system_prompt=context.system_prompt,
        tools=tools,
        max_steps=config.agent.max_steps,
        workspace_dir=str(paths.workspace_dir),
        logger=logger,
        policy=policy,
        tool_result_config=context.config.policy_config.tool_results,
        recovery_dir=resolved_recovery_dir,
        recovery_tracker=recovery_tracker,
        observable_context=observable_context,
        session_manager=session_manager,
    )

    # 设置会话消息历史
    if messages:
        agent._loop.set_messages(messages)

    # 设置会话存储和会话管理器（用于元数据同步更新）
    store = session_manager._get_or_create_store(meta.session_id)
    agent._loop.set_session_store(store, session_manager)
    agent.set_approval_mode(meta.approval_mode, persist=False)

    services = RuntimeServices(
        llm_client=llm_client,
        tools=tools,
        tool_registry=tool_registry,
        policy=policy,
        logger=logger,
        recovery_tracker=recovery_tracker,
        observable_context=observable_context,
        agent=agent,
        session_manager=session_manager,
    )
    return RuntimeBundle(paths=paths, context=context, services=services)


def check_config(config: Config, config_path: Path) -> list[str]:
    """返回面向用户的配置校验错误。"""
    errors: list[str] = []

    if not config_path.exists():
        errors.append(f"Config file does not exist: {config_path}")
    if not config.llm.api_key or config.llm.api_key == "YOUR_API_KEY_HERE":
        errors.append("API key is not configured.")
    if config.llm.provider.value not in {"anthropic", "openai"}:
        errors.append(f"Unsupported provider: {config.llm.provider}")

    system_prompt_path = resolve_system_prompt_path(config, config_path)
    if not system_prompt_path.exists():
        errors.append(f"System prompt file does not exist: {system_prompt_path}")

    return errors
