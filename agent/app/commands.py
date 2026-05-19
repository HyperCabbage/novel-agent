"""Sprite 应用层斜杠命令。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlparse

from agent.app.history import summarize_history
from agent.app.runtime import RuntimeBundle
from agent.policy.engine import (
    APPROVAL_MODE_DEFAULT,
    APPROVAL_MODE_NEVER,
    APPROVAL_MODE_ON_REQUEST,
)
from agent.session.models import SessionMeta
from agent.skills.loader import SkillLoader

CommandAction = Literal["continue", "exit", "reload"]
APPROVAL_MODE_VALUES = (
    APPROVAL_MODE_DEFAULT,
    APPROVAL_MODE_ON_REQUEST,
    APPROVAL_MODE_NEVER,
)


@dataclass
class CommandResult:
    """斜杠命令结构化结果。"""

    action: CommandAction = "continue"
    title: str = ""
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)


CommandHandler = Callable[[str, RuntimeBundle], CommandResult | Awaitable[CommandResult]]


@dataclass(frozen=True)
class CommandSpec:
    """单条命令定义。"""

    name: str
    description: str
    handler: CommandHandler
    aliases: tuple[str, ...] = ()


def mask_secret(value: str) -> str:
    """掩码显示敏感值。"""
    if not value:
        return "<missing>"
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}...{value[-4:]}"


def host_only(url: str) -> str:
    """返回 URL 主机。"""
    parsed = urlparse(url)
    return parsed.netloc or url


def session_preview(meta: SessionMeta) -> str:
    """返回会话预览文本。"""
    return meta.preview_text or meta.title or meta.session_id[:8]


def short_session_id(session_id: str) -> str:
    """返回短会话 ID。"""
    return session_id[:8]


def config_summary(bundle: RuntimeBundle) -> dict[str, str]:
    """返回脱敏后的配置摘要。"""
    config = bundle.context.config
    grouped = config.tools.grouped
    return {
        "config_path": str(bundle.paths.config_path),
        "home_dir": config.home_dir or "",
        "provider": config.llm.provider.value,
        "model": config.llm.model,
        "api_base_host": host_only(config.llm.api_base),
        "api_key": mask_secret(config.llm.api_key),
        "max_tokens": str(config.llm.max_tokens),
        "workspace": str(bundle.paths.workspace_dir),
        "max_steps": str(config.agent.max_steps),
        "system_prompt": str(bundle.paths.system_prompt_path),
        "memory_file": str(bundle.paths.memory_file),
        "log_dir": str(bundle.paths.log_dir),
        "history_file": str(bundle.paths.history_file),
        "file_tools": str(grouped.filesystem.enabled),
        "bash": str(grouped.shell.enabled),
        "memory": str(grouped.memory.enabled),
        "skills": str(grouped.skills.enabled),
        "allow_outside_workspace": str(grouped.filesystem.allow_outside_workspace),
    }


def _skill_loader(bundle: RuntimeBundle) -> SkillLoader:
    """构造 skill 加载器。"""
    return SkillLoader.with_bundled_skills(str(bundle.paths.skills_dir))


def skill_result(skill_name: str, bundle: RuntimeBundle) -> CommandResult:
    """返回指定 skill 的完整内容。"""
    if not skill_name:
        return CommandResult(title="Skill name required", message="Usage: /skill <name>")

    loader = _skill_loader(bundle)
    loader.discover_skills()
    skill = loader.get_skill(skill_name)
    if skill is None:
        return CommandResult(title="Skill not found", message=f"Skill '{skill_name}' does not exist.")

    return CommandResult(
        title=f"Skill: {skill.name}",
        message=skill.to_prompt(),
        data={"path": str(skill.skill_path.parent if skill.skill_path else "")},
    )


async def handle_app_command(command: str, bundle: RuntimeBundle) -> CommandResult:
    """处理应用层斜杠命令。"""
    parts = command.strip().split(maxsplit=1)
    name = parts[0].lower() if parts else ""
    argument = parts[1].strip() if len(parts) > 1 else ""

    spec = command_registry().get(name)
    if spec is None:
        return CommandResult(title="Unknown command", message=f"Unsupported command: {name}")

    result = spec.handler(argument, bundle)
    if isinstance(result, Awaitable):
        return await result
    return result


def _handle_exit(_: str, __: RuntimeBundle) -> CommandResult:
    """退出命令。"""
    return CommandResult(action="exit", title="Exit", message="Bye.")


def _handle_help(_: str, __: RuntimeBundle) -> CommandResult:
    """帮助命令。"""
    return CommandResult(
        title="Help",
        data={"commands": [{"command": spec.name, "description": spec.description} for spec in command_menu()]},
    )


def _handle_init(_: str, __: RuntimeBundle) -> CommandResult:
    """重新初始化命令。"""
    return CommandResult(action="reload", title="Initialize", message="Re-running Sprite initialization.")


def _handle_clear(_: str, bundle: RuntimeBundle) -> CommandResult:
    """清空当前会话。"""
    bundle.services.agent.clear_history()
    return CommandResult(title="Clear", message="Conversation cleared.")


def _handle_history(_: str, bundle: RuntimeBundle) -> CommandResult:
    """返回历史摘要。"""
    summary = summarize_history(bundle)
    return CommandResult(
        title="History",
        data={"messages": summary.message_count, "estimated_tokens": summary.estimated_tokens},
    )


def _handle_tools(_: str, bundle: RuntimeBundle) -> CommandResult:
    """返回启用工具列表。"""
    return CommandResult(
        title="Tools",
        data={"tools": [{"name": tool.name, "description": tool.description} for tool in bundle.services.tool_registry.list_tools()]},
    )


def _handle_config(_: str, bundle: RuntimeBundle) -> CommandResult:
    """返回当前配置摘要。"""
    return CommandResult(title="Config", data={"config": config_summary(bundle)})


def _handle_skills(_: str, bundle: RuntimeBundle) -> CommandResult:
    """列出可用 skills。"""
    loader = _skill_loader(bundle)
    skills = loader.discover_skills()
    return CommandResult(
        title="Skills",
        data={
            "skills": [
                {"name": skill.name, "description": skill.description, "path": str(skill.skill_path or "")}
                for skill in skills
            ]
        },
    )


def _handle_skill(argument: str, bundle: RuntimeBundle) -> CommandResult:
    """显示指定 skill 内容。"""
    return skill_result(argument, bundle)


def _approval_mode_message(mode: str) -> str:
    """返回审批模式说明文本。"""
    if mode == APPROVAL_MODE_NEVER:
        return "Approval mode: never\nASK_USER tools will auto-allow in this session; built-in denies still apply."
    if mode == APPROVAL_MODE_ON_REQUEST:
        return "Approval mode: on-request\nASK_USER tools will continue to prompt in this session."
    return "Approval mode: default\nThis session follows the configured default approval policy."


def _handle_approvals(argument: str, bundle: RuntimeBundle) -> CommandResult:
    """查看或设置当前会话审批模式。"""
    agent = bundle.services.agent
    mode = argument.strip().lower()

    if not mode:
        current_mode = agent.get_approval_mode() if hasattr(agent, "get_approval_mode") else APPROVAL_MODE_DEFAULT
        return CommandResult(title="Approvals", message=_approval_mode_message(current_mode))

    if mode not in APPROVAL_MODE_VALUES:
        return CommandResult(
            title="Approvals",
            message="Usage: /approvals [default|on-request|never]",
        )

    if hasattr(agent, "set_approval_mode"):
        current_mode = agent.set_approval_mode(mode)
    else:
        current_mode = mode
        if hasattr(bundle.services.policy, "set_approval_mode"):
            bundle.services.policy.set_approval_mode(mode)
        if bundle.services.session_manager is not None:
            bundle.services.session_manager.set_current_approval_mode(None if mode == APPROVAL_MODE_DEFAULT else mode)

    return CommandResult(title="Approvals", message=_approval_mode_message(current_mode))


def _handle_session(argument: str, bundle: RuntimeBundle) -> CommandResult:
    """处理会话管理命令。"""
    from agent.session.manager import SessionManager, SessionNotFoundError

    parts = argument.strip().split(maxsplit=1)
    subcommand = parts[0].lower() if parts else ""
    subarg = parts[1].strip() if len(parts) > 1 else ""

    try:
        manager = bundle.services.session_manager
        if manager is None:
            manager = SessionManager(base_dir=bundle.context.config.paths.sessions_dir)

        if subcommand == "list":
            sessions = manager.list_sessions()
            if not sessions:
                return CommandResult(title="Sessions", message="No sessions found.")

            lines = []
            for meta in sessions[:20]:
                marker = "* " if meta.session_id == manager.current_session_id else "  "
                lines.append(
                    f"{marker}{session_preview(meta)}\n"
                    f"  {short_session_id(meta.session_id)}  {meta.message_count} msg  {meta.updated_at.strftime('%Y-%m-%d %H:%M')}"
                )

            extra = f"\n\n... and {len(sessions) - 20} more." if len(sessions) > 20 else ""
            return CommandResult(title="Sessions", message="\n\n".join(lines) + extra)

        if subcommand == "delete":
            if not subarg:
                return CommandResult(title="Session delete", message="Usage: /session delete <session_id>")

            if hasattr(bundle.services.agent, "delete_session"):
                was_deleted, current_hint, _ = bundle.services.agent.delete_session(subarg)
            else:
                was_deleted, current_hint = manager.delete_session(subarg)
            if not was_deleted:
                return CommandResult(title="Session delete", message=f"Session {short_session_id(subarg)} not found.")

            message = f"Deleted session {short_session_id(subarg)}."
            if current_hint:
                message += f"\n{current_hint}"
            return CommandResult(title="Session deleted", message=message)

        if subcommand == "info":
            meta = manager.index.get_session(subarg) if subarg else manager.get_current_meta()
            if meta is None:
                return CommandResult(title="Session info", message="Session not found.")

            return CommandResult(
                title="Session info",
                data={
                    "session_id": meta.session_id,
                    "title": meta.title,
                    "preview_text": meta.preview_text,
                    "approval_mode": meta.approval_mode or APPROVAL_MODE_DEFAULT,
                    "created_at": meta.created_at.isoformat(),
                    "updated_at": meta.updated_at.isoformat(),
                    "message_count": meta.message_count,
                    "tokens_used": meta.tokens_used,
                    "cwd": meta.cwd,
                    "model": meta.model,
                },
            )

        if subcommand == "new":
            title = subarg if subarg else None
            if hasattr(bundle.services.agent, "create_session"):
                meta, _ = bundle.services.agent.create_session(title=title)
            else:
                cwd = bundle.paths.workspace_dir if hasattr(bundle, "paths") else None
                model = bundle.context.config.llm.model if bundle and bundle.context else None
                meta = manager.create_session(title=title, cwd=str(cwd) if cwd else None, model=model)
            return CommandResult(
                title="Session created",
                message=f"New session created: {session_preview(meta)}",
            )

        if subcommand == "switch":
            if not subarg:
                return CommandResult(title="Session switch", message="Usage: /session switch <session_id>")

            try:
                if hasattr(bundle.services.agent, "switch_session"):
                    meta, _ = bundle.services.agent.switch_session(subarg)
                else:
                    meta, _ = manager.switch_session(subarg)
                return CommandResult(
                    title="Session switched",
                    message=f"Resumed session: {session_preview(meta)}",
                )
            except SessionNotFoundError:
                return CommandResult(title="Error", message=f"Session {short_session_id(subarg)} not found.")

        return CommandResult(
            title="Session commands",
            message=(
                "Available commands:\n"
                "- /session list\n"
                "- /session new [title]\n"
                "- /session switch <id>\n"
                "- /session info [id]\n"
                "- /session delete <id>"
            ),
        )

    except SessionNotFoundError as exc:
        return CommandResult(title="Error", message=str(exc))
    except Exception as exc:
        return CommandResult(title="Error", message=f"Session error: {exc}")


COMMAND_SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(name="/help", description="显示可用命令。", handler=_handle_help),
    CommandSpec(name="/init", description="重新运行初始化并重载运行时。", handler=_handle_init),
    CommandSpec(name="/config", description="显示脱敏后的当前配置。", handler=_handle_config),
    CommandSpec(name="/tools", description="显示启用工具。", handler=_handle_tools),
    CommandSpec(name="/skills", description="列出可用 skills。", handler=_handle_skills),
    CommandSpec(name="/skill", description="显示指定 skill 的完整内容。", handler=_handle_skill),
    CommandSpec(name="/session", description="会话管理：list/new/switch/info/delete。", handler=_handle_session),
    CommandSpec(name="/approvals", description="查看或设置当前会话审批模式。", handler=_handle_approvals),
    CommandSpec(name="/history", description="显示当前会话消息数和 token 估算。", handler=_handle_history),
    CommandSpec(name="/clear", description="清空当前会话。", handler=_handle_clear),
    CommandSpec(name="/exit", description="退出 Sprite。", handler=_handle_exit, aliases=("/quit",)),
)


def command_registry() -> dict[str, CommandSpec]:
    """返回命令查找表。"""
    registry: dict[str, CommandSpec] = {}
    for spec in COMMAND_SPECS:
        registry[spec.name] = spec
        for alias in spec.aliases:
            registry[alias] = spec
    return registry


def command_menu() -> tuple[CommandSpec, ...]:
    """返回按展示顺序排列的命令定义。"""
    return COMMAND_SPECS
