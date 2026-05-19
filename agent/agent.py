"""智能体运行时入口。"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from agent.config.defaults import DEFAULT_MAX_STEPS
from agent.core.interfaces import Tool
from agent.core.observable import ObservableContext
from agent.core.recovery_tracker import RecoveryTracker
from agent.core.types import AgentEventHandler, Message
from agent.llm import LLMClient
from agent.log import StructuredLogger
from agent.loop import AgentLoop
from agent.policy.approvals import ApprovalProvider
from agent.policy.config import ToolResultConfig
from agent.policy.engine import APPROVAL_MODE_DEFAULT, Policy
from agent.session.manager import SessionManager
from agent.session.models import SessionMeta

if TYPE_CHECKING:
    from agent.config.models import StreamingConfig


class Agent:
    """面向应用层的智能体运行时封装。"""

    def __init__(
        self,
        llm_client: LLMClient,
        system_prompt: str,
        tools: list[Tool],
        max_steps: int = DEFAULT_MAX_STEPS,
        workspace_dir: str = "./workspace",
        token_limit: int = 80000,
        logger: StructuredLogger | None = None,
        policy: Policy | None = None,
        tool_result_config: ToolResultConfig | None = None,
        recovery_dir: str | Path | None = None,
        recovery_tracker: RecoveryTracker | None = None,
        observable_context: ObservableContext | None = None,
        session_manager: SessionManager | None = None,
        approval_provider: ApprovalProvider | None = None,
    ) -> None:
        self.workspace_dir = Path(workspace_dir)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        if "Current Workspace" not in system_prompt:
            workspace_info = (
                f"\n\n## Current Workspace\nYou are currently working in: `{self.workspace_dir.absolute()}`\n"
                "All relative paths will be resolved relative to this directory."
            )
            system_prompt = system_prompt + workspace_info

        self.system_prompt = system_prompt
        self.logger = logger or StructuredLogger()
        self.policy = policy or Policy()
        self.cancel_event: asyncio.Event | None = None
        self.max_steps = max_steps
        self._session_manager = session_manager

        if session_manager and session_manager.current_session_id:
            self.session_id = session_manager.current_session_id
        else:
            self.session_id = str(uuid.uuid4())

        self.recovery_tracker = recovery_tracker or RecoveryTracker(recovery_dir=recovery_dir)
        self.observable_context = observable_context or ObservableContext()
        self._loop = AgentLoop(
            llm_client=llm_client,
            system_prompt=system_prompt,
            tools=tools,
            max_steps=max_steps,
            token_limit=token_limit,
            logger=self.logger,
            policy=self.policy,
            tool_result_config=tool_result_config,
            observable_context=self.observable_context,
            recovery_tracker=self.recovery_tracker,
            session_id=self.session_id,
            workspace_dir=str(self.workspace_dir),
            approval_provider=approval_provider,
        )

    @property
    def session_manager(self) -> SessionManager | None:
        """返回会话管理器。"""
        return self._session_manager

    @property
    def messages(self) -> list[Message]:
        """暴露当前消息列表。"""
        return self._loop.messages

    def add_user_message(self, content: str) -> None:
        """追加用户消息。"""
        if not content or not content.strip():
            return
        self._loop.add_user_message(content)

    def clear_history(self) -> None:
        """清空历史但保留 system prompt。"""
        self._loop.clear_history()

    async def run(
        self,
        event_handler: AgentEventHandler | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> str:
        """运行非流式主循环。"""
        if cancel_event is not None:
            self.cancel_event = cancel_event
        return await self._loop.run(cancel_event=cancel_event, event_handler=event_handler)

    async def run_streaming(
        self,
        event_handler: AgentEventHandler | None = None,
        cancel_event: asyncio.Event | None = None,
        streaming_config: StreamingConfig | None = None,
    ) -> str:
        """运行流式主循环。"""
        if cancel_event is not None:
            self.cancel_event = cancel_event
        return await self._loop.run_streaming(
            cancel_event=cancel_event,
            event_handler=event_handler,
            streaming_config=streaming_config,
        )

    def get_history(self) -> list[Message]:
        """返回消息历史副本。"""
        return self._loop.get_history()

    def estimate_tokens(self) -> int:
        """估算当前上下文 token 数。"""
        return self._loop.estimate_tokens()

    def get_approval_mode(self) -> str:
        """返回当前会话的审批模式。"""
        return self.policy.get_approval_mode()

    def set_approval_mode(self, mode: str | None, *, persist: bool = True) -> str:
        """设置当前会话审批模式。"""
        self.policy.set_approval_mode(mode)
        if persist and self._session_manager is not None:
            normalized = None if mode in {None, APPROVAL_MODE_DEFAULT} else mode
            self._session_manager.set_current_approval_mode(normalized)
        return self.policy.get_approval_mode()

    def list_sessions(self) -> list[SessionMeta]:
        """列出当前可用会话。"""
        if self._session_manager is None:
            return []
        return self._session_manager.list_sessions()

    def current_session_id(self) -> str | None:
        """返回当前会话 ID。"""
        if self._session_manager is None:
            return None
        return self._session_manager.current_session_id

    def create_session(self, title: str | None = None) -> tuple[SessionMeta, list[Message]]:
        """创建并切换到新会话。"""
        if self._session_manager is None:
            raise RuntimeError("Session manager is not available.")
        meta = self._session_manager.create_session(
            title=title,
            cwd=str(self.workspace_dir),
            model=getattr(self._loop.llm, "model", None),
        )
        store = self._session_manager._get_or_create_store(meta.session_id)
        self._loop.set_session_store(store, self._session_manager)
        self._loop.set_messages([Message(role="system", content=self.system_prompt)])
        self.session_id = meta.session_id
        self.set_approval_mode(meta.approval_mode, persist=False)
        return meta, self.get_history()

    def switch_session(self, session_id: str) -> tuple[SessionMeta, list[Message]]:
        """切换到指定会话。"""
        if self._session_manager is None:
            raise RuntimeError("Session manager is not available.")
        meta, messages = self._session_manager.switch_session(session_id)
        store = self._session_manager._get_or_create_store(meta.session_id)
        self._loop.set_session_store(store, self._session_manager)
        self._loop.set_messages(messages or [Message(role="system", content=self.system_prompt)])
        self.session_id = meta.session_id
        self.set_approval_mode(meta.approval_mode, persist=False)
        return meta, self.get_history()

    def delete_session(self, session_id: str) -> tuple[bool, str, list[Message]]:
        """删除会话，必要时切换到其它会话。"""
        if self._session_manager is None:
            raise RuntimeError("Session manager is not available.")

        is_current = self._session_manager.current_session_id == session_id
        deleted, hint = self._session_manager.delete_session(session_id)
        if not deleted:
            return False, hint, self.get_history()

        if is_current:
            sessions = self._session_manager.list_sessions()
            if sessions:
                self.switch_session(sessions[0].session_id)
            else:
                self.create_session()
        return True, hint, self.get_history()

    def set_approval_provider(self, provider: ApprovalProvider | None) -> None:
        """设置审批提供者。"""
        self._loop.set_approval_provider(provider)
