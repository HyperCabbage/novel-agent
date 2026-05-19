"""Agent Loop 状态机核心实现。"""

from __future__ import annotations

import asyncio
import inspect
import logging
import traceback
from collections.abc import AsyncGenerator
from pathlib import Path
from time import time
from typing import TYPE_CHECKING

import tiktoken

_logger = logging.getLogger(__name__)

from agent.config.defaults import DEFAULT_MAX_STEPS
from agent.core.context import StepContext
from agent.core.interfaces import Tool, ToolResult
from agent.core.invocation_tracker import (
    extract_tool_category,
    generate_invocation_id,
    get_tool_source,
    sanitize_arguments,
)
from agent.core.observable import (
    ObservableContext,
    ObservableEvent,
    ObservableEventType,
    ToolInvocation,
)
from agent.core.recovery_tracker import RecoveryTracker
from agent.core.state import AgentState, StopReason
from agent.core.types import (
    AgentEvent,
    AgentEventHandler,
    AgentEventType,
    LLMResponse,
    Message,
    StreamDelta,
    ToolCall,
)
from agent.llm import LLMClient
from agent.log import StructuredLogger
from agent.loop.accumulator import AssistantAccumulator
from agent.loop.detector import LoopDetector
from agent.policy.approvals import ApprovalProvider, ApprovalRequest
from agent.policy.config import ToolResultConfig
from agent.policy.decision import Decision
from agent.policy.engine import Policy
from agent.session.manager import SessionManager
from agent.session.store import SessionStore
from agent.tools.result import StructuredToolResult, ToolResultMetadata
from agent.tools.result_processor import process_large_result

if TYPE_CHECKING:
    from agent.config.models import StreamingConfig


class AgentLoop:
    """Agent 主循环状态机。"""

    def __init__(
        self,
        llm_client: LLMClient,
        system_prompt: str,
        tools: list[Tool],
        max_steps: int = DEFAULT_MAX_STEPS,
        token_limit: int = 80000,
        logger: StructuredLogger | None = None,
        event_handler: AgentEventHandler | None = None,
        workspace_dir: str | None = None,
        policy: Policy | None = None,
        tool_result_config: ToolResultConfig | None = None,
        observable_context: ObservableContext | None = None,
        recovery_tracker: RecoveryTracker | None = None,
        session_id: str | None = None,
        session_store: SessionStore | None = None,
        approval_provider: ApprovalProvider | None = None,
    ) -> None:
        if workspace_dir and "Current Workspace" not in system_prompt:
            workspace_path = Path(workspace_dir).absolute()
            workspace_info = (
                f"\n\n## Current Workspace\nYou are currently working in: `{workspace_path}`\n"
                "All relative paths will be resolved relative to this directory."
            )
            system_prompt = system_prompt + workspace_info

        self.llm = llm_client
        self.system_prompt = system_prompt
        self.tools = {tool.name: tool for tool in tools}
        self.max_steps = max_steps
        self.token_limit = token_limit
        self.logger = logger or StructuredLogger()
        self.event_handler = event_handler
        self.policy = policy or Policy()
        self.tool_result_config = tool_result_config or ToolResultConfig()
        self.observable_context = observable_context or ObservableContext()
        self.recovery_tracker = recovery_tracker or RecoveryTracker()
        self.session_id = session_id or self.observable_context.run_id
        self._session_store = session_store
        self._session_manager: SessionManager | None = None
        self._approval_provider = approval_provider

        self.messages: list[Message] = [Message(role="system", content=system_prompt)]
        self.loop_detector = LoopDetector()
        self.accumulator = AssistantAccumulator()

        self._state = AgentState.IDLE
        self._step_context: StepContext | None = None
        self._skip_next_token_check = False
        self._cancel_event: asyncio.Event | None = None
        self._current_turn = None

    async def _emit(self, event: AgentEvent) -> None:
        """向展示层发送结构化事件。"""
        if self.event_handler is None:
            return
        result = self.event_handler(event)
        if inspect.isawaitable(result):
            await result

    def set_approval_provider(self, provider: ApprovalProvider | None) -> None:
        self._approval_provider = provider

    def clear_history(self) -> None:
        """清空消息历史，但保留系统提示词。"""
        self.messages = self.messages[:1]
        self._persist_messages()

    def _current_user_input(self) -> str:
        """返回当前轮最后一条用户消息。"""
        for message in reversed(self.messages):
            if message.role == "user":
                if isinstance(message.content, str):
                    return message.content
                return str(message.content)
        return ""

    def _record_observable_event(
        self,
        event_type: ObservableEventType,
        *,
        context: StepContext | None = None,
        invocation_id: str | None = None,
        content: str | None = None,
        metadata: dict[str, object] | None = None,
        level: str = "info",
        source: str = "agent_loop",
    ) -> ObservableEvent:
        """记录可观测事件。"""
        event = ObservableEvent(
            event_type=event_type.value,
            source=source,
            step_id=context.step_id if context else None,
            invocation_id=invocation_id,
            content=content,
            metadata=metadata or {},
            level=level,
        )
        return event

    def _record_recovery_point(
        self,
        context: StepContext | None,
        *,
        recovery_point: str,
        reason: str | None = None,
    ) -> None:
        """写入恢复点。"""
        self.recovery_tracker.record_recovery_point(
            session_id=self.session_id,
            turn_id=context.turn_id if context else (self._current_turn.turn_id if self._current_turn else None),
            step_id=context.step_id if context else None,
            recovery_point=recovery_point,
            reason=reason,
            log_file_path=self.logger.get_log_file_path(),
        )

    async def prepare_step(self, step: int) -> StepContext:
        """阶段 1: 准备步骤。"""
        if self._current_turn is None:
            self._current_turn = self.observable_context.create_new_turn(self._current_user_input())

        observable_step = self._current_turn.create_new_step()
        context = StepContext(
            step_number=step,
            turn_id=self._current_turn.turn_id,
            step_id=observable_step.step_id,
            state=AgentState.PREPARING,
        )

        self._record_recovery_point(context, recovery_point="step_start", reason="step_started")

        if self._cancel_event and self._cancel_event.is_set():
            context.stop_reason = StopReason.CANCELLED
            return context

        estimated_tokens = self._estimate_tokens()
        if estimated_tokens > self.token_limit:
            await self._summarize_messages()
            estimated_tokens = self._estimate_tokens()

        if estimated_tokens > self.token_limit:
            context.stop_reason = StopReason.TOKEN_BUDGET_EXCEEDED
            return context

        context.set_state(AgentState.CALLING_MODEL)
        self._step_context = context
        return context

    async def call_model(self, context: StepContext) -> LLMResponse | None:
        """阶段 2: 调用模型。"""
        from agent.core.retry import RetryExhaustedError

        tool_list = list(self.tools.values())
        self.logger.log_request(messages=self.messages, tools=tool_list, step_id=context.step_id)

        try:
            response = await self.llm.generate(messages=self.messages, tools=tool_list)
            self.logger.log_response(
                content=response.content,
                thinking=response.thinking,
                tool_calls=response.tool_calls,
                finish_reason=response.finish_reason,
                step_id=context.step_id,
            )
            # 调试日志
            if response.tool_calls:
                tool_names = [tc.function.name for tc in response.tool_calls]
                _logger.info("[AGENT] Step %s: tool calls: %s", context.step_number, tool_names)
            else:
                preview = (response.content or "")[:200]
                _logger.info("[AGENT] Step %s: no tool calls, text: %s...", context.step_number, preview)
            return response
        except RetryExhaustedError as exc:
            context.error = f"LLM call failed after {exc.attempts} retries: {str(exc.last_exception)}"
            context.set_state(AgentState.ERROR)
            return None
        except Exception as exc:
            context.error = f"LLM call failed: {str(exc)}"
            context.set_state(AgentState.ERROR)
            return None

    async def commit_assistant_message(
        self,
        context: StepContext,
        response: LLMResponse,
        *,
        emit_events: bool = True,
    ) -> None:
        """阶段 3: 提交助手消息。"""
        message = Message(
            role="assistant",
            content=response.content,
            thinking=response.thinking,
            tool_calls=response.tool_calls,
        )
        self.messages.append(message)

        if emit_events and response.thinking:
            await self._emit(AgentEvent(type=AgentEventType.THINKING, content=response.thinking))
        if emit_events and response.content:
            await self._emit(AgentEvent(type=AgentEventType.ASSISTANT_MESSAGE, content=response.content))

        context.set_state(AgentState.EXECUTING_TOOLS)

    def _tool_metadata(self, tool: Tool, tool_name: str) -> tuple[str, str]:
        """推断工具来源和分类。"""
        metadata = getattr(tool, "metadata", None)
        if metadata is not None:
            source = metadata.source.value
            category = metadata.category.value
            return source, category
        return get_tool_source(tool_name), extract_tool_category(tool_name)

    async def _build_structured_result(
        self,
        tool_name: str,
        tool: Tool | None,
        result: ToolResult,
        *,
        duration_ms: int = 0,
    ) -> StructuredToolResult:
        """将工具结果转换为结构化结果并执行统一裁剪。"""
        tool_metadata = getattr(tool, "metadata", None) if tool is not None else None
        metadata = ToolResultMetadata(
            duration_ms=duration_ms,
            tool_source=tool_metadata.source if tool_metadata else None,
            tool_category=tool_metadata.category if tool_metadata else None,
            risk_level=tool_metadata.risk_level if tool_metadata else None,
        )

        for field_name in ("stdout", "stderr", "exit_code"):
            if hasattr(result, field_name):
                setattr(metadata, field_name, getattr(result, field_name))

        structured = StructuredToolResult(
            success=result.success,
            content=result.content,
            error=result.error,
            metadata=metadata,
        )
        structured = await process_large_result(structured, self.tool_result_config)
        if structured.model_content is None:
            structured.model_content = structured.content
        return structured

    async def execute_tool_calls(
        self, context: StepContext, tool_calls: list[ToolCall]
    ) -> dict[str, StructuredToolResult]:
        """阶段 4: 执行工具调用。"""
        results: dict[str, StructuredToolResult] = {}

        observable_step = None
        if self._current_turn is not None:
            for step in self._current_turn.steps:
                if step.step_id == context.step_id:
                    observable_step = step
                    break

        for tool_call in tool_calls:
            tool_name = tool_call.function.name
            args = tool_call.function.arguments
            invocation_id = generate_invocation_id()

            if self.loop_detector.is_loop(tool_name, args):
                context.stop_reason = StopReason.LOOP_DETECTED
                blocked_result = ToolResult(
                    success=False,
                    content="",
                    error="Loop detected: same tool and arguments called recently",
                )
                results[tool_call.id] = await self._build_structured_result(
                    tool_name,
                    self.tools.get(tool_name),
                    blocked_result,
                )
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.TOOL_RESULT,
                        content=f"Loop detected for {tool_name}",
                        data={"tool_call_id": tool_call.id, "name": tool_name, "success": False},
                    )
                )
                continue

            if tool_name not in self.tools:
                unknown_tool = ToolResult(success=False, content="", error=f"Unknown tool: {tool_name}")
                results[tool_call.id] = await self._build_structured_result(tool_name, None, unknown_tool)
                self.loop_detector.record_failure(tool_name, args)
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.TOOL_CALL,
                        content=tool_name,
                        data={
                            "tool_call_id": tool_call.id,
                            "invocation_id": invocation_id,
                            "name": tool_name,
                            "arguments": args,
                        },
                    )
                )
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.TOOL_RESULT,
                        content=f"Unknown tool: {tool_name}",
                        data={
                            "tool_call_id": tool_call.id,
                            "invocation_id": invocation_id,
                            "name": tool_name,
                            "success": False,
                            "error": f"Unknown tool: {tool_name}",
                        },
                    )
                )
                continue

            tool = self.tools[tool_name]
            tool_source, tool_category = self._tool_metadata(tool, tool_name)
            sanitized_arguments, was_sanitized = sanitize_arguments(args)
            policy_result = self.policy.check(tool_name, tool_category, args)
            if policy_result.decision == Decision.DENY:
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.TOOL_CALL,
                        content=tool_name,
                        data={
                            "tool_call_id": tool_call.id,
                            "invocation_id": invocation_id,
                            "name": tool_name,
                            "arguments": sanitized_arguments,
                        },
                    )
                )
                denied_result = ToolResult(
                    success=False,
                    content="",
                    error=policy_result.justification or "Tool execution denied by policy",
                )
                results[tool_call.id] = await self._build_structured_result(tool_name, tool, denied_result)
                self.loop_detector.record_failure(tool_name, args)
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.TOOL_RESULT,
                        content=str(results[tool_call.id].error or ""),
                        data={
                            "tool_call_id": tool_call.id,
                            "invocation_id": invocation_id,
                            "name": tool_name,
                            "success": False,
                            "error": results[tool_call.id].error,
                        },
                    )
                )
                continue

            invocation = ToolInvocation(
                invocation_id=invocation_id,
                step_id=context.step_id,
                tool_name=tool_name,
                tool_source=tool_source,
                tool_category=tool_category,
                arguments=sanitized_arguments,
                arguments_sanitized=was_sanitized,
            )
            context.invocations.append(invocation)
            if observable_step is not None:
                observable_step.add_invocation(invocation)

            await self._emit(
                AgentEvent(
                    type=AgentEventType.TOOL_CALL,
                    content=tool_name,
                    data={
                        "tool_call_id": tool_call.id,
                        "invocation_id": invocation_id,
                        "name": tool_name,
                        "arguments": sanitized_arguments,
                    },
                )
            )

            if policy_result.decision == Decision.ASK_USER:
                if self._approval_provider is None:
                    approval_result = ToolResult(
                        success=False,
                        content="",
                        error=(
                            "Tool execution requires approval, but interactive approval is not available in the current "
                            "runtime."
                        ),
                    )
                    results[tool_call.id] = await self._build_structured_result(tool_name, tool, approval_result)
                    invocation.success = False
                    invocation.error = results[tool_call.id].error
                    await self._emit(
                        AgentEvent(
                            type=AgentEventType.TOOL_RESULT,
                            content=str(results[tool_call.id].error or ""),
                            data={
                                "tool_call_id": tool_call.id,
                                "invocation_id": invocation_id,
                                "name": tool_name,
                                "success": False,
                                "error": results[tool_call.id].error,
                            },
                        )
                    )
                    continue

                approval_response = await self._approval_provider.request_approval(
                    ApprovalRequest(
                        tool_call={
                            "id": tool_call.id,
                            "name": tool_name,
                            "arguments": sanitized_arguments,
                            "invocation_id": invocation_id,
                        },
                        metadata=getattr(tool, "metadata", None),
                        decision=policy_result.decision,
                        justification=policy_result.justification,
                    )
                )
                if not approval_response.approved:
                    denied_by_user = ToolResult(
                        success=False,
                        content="",
                        error=approval_response.reason or "Tool execution denied by user",
                    )
                    results[tool_call.id] = await self._build_structured_result(tool_name, tool, denied_by_user)
                    invocation.success = False
                    invocation.error = results[tool_call.id].error
                    self.loop_detector.record_failure(tool_name, args)
                    await self._emit(
                        AgentEvent(
                            type=AgentEventType.TOOL_RESULT,
                            content=str(results[tool_call.id].error or ""),
                            data={
                                "tool_call_id": tool_call.id,
                                "invocation_id": invocation_id,
                                "name": tool_name,
                                "success": False,
                                "error": results[tool_call.id].error,
                            },
                        )
                    )
                    self._record_recovery_point(
                        context,
                        recovery_point="tool_completed",
                        reason="tool_denied",
                    )
                    continue

            started_at = time()
            try:
                raw_result = await tool.execute(**args)
                invocation.end_time = time()
                invocation.duration_ms = (invocation.end_time - started_at) * 1000
                result = await self._build_structured_result(
                    tool_name,
                    tool,
                    raw_result,
                    duration_ms=int(invocation.duration_ms),
                )
                results[tool_call.id] = result
                invocation.success = result.success
                invocation.error = result.error
                preview = result.get_display_text() if result.success else result.error or ""
                invocation.result_preview = preview[:2000] if preview else None

                self.logger.log_tool_result(
                    tool_name=tool_name,
                    arguments=args,
                    result_success=result.success,
                    result_content=result.model_content if result.success else None,
                    result_error=result.error if not result.success else None,
                    step_id=context.step_id,
                    invocation_id=invocation_id,
                )

                if result.success:
                    self.loop_detector.record_success()
                else:
                    self.loop_detector.record_failure(tool_name, args)
            except Exception as exc:
                error_detail = f"{type(exc).__name__}: {str(exc)}"
                error_trace = traceback.format_exc()
                failed_result = ToolResult(
                    success=False,
                    content="",
                    error=f"Tool execution failed: {error_detail}\n\nTraceback:\n{error_trace}",
                )
                invocation.end_time = time()
                invocation.duration_ms = (invocation.end_time - started_at) * 1000
                results[tool_call.id] = await self._build_structured_result(
                    tool_name,
                    tool,
                    failed_result,
                    duration_ms=int(invocation.duration_ms),
                )
                invocation.success = False
                invocation.error = results[tool_call.id].error
                self.loop_detector.record_failure(tool_name, args)

            emit_result = results[tool_call.id]
            self._record_recovery_point(
                context,
                recovery_point="tool_completed",
                reason="tool_success" if emit_result.success else "tool_failed",
            )
            await self._emit(
                AgentEvent(
                    type=AgentEventType.TOOL_RESULT,
                    content=emit_result.content if emit_result.success else str(emit_result.error),
                    data={
                        "tool_call_id": tool_call.id,
                        "invocation_id": invocation_id,
                        "name": tool_name,
                        "success": emit_result.success,
                        "error": emit_result.error,
                    },
                )
            )

        context.tool_call_results = results
        return results

    async def commit_tool_results(
        self, context: StepContext, tool_results: dict[str, StructuredToolResult], tool_calls: list[ToolCall]
    ) -> None:
        """阶段 5: 提交工具结果。"""
        del context
        tool_name_map = {tc.id: tc.function.name for tc in tool_calls}

        for tool_call_id, result in tool_results.items():
            tool_name = tool_name_map.get(tool_call_id, "unknown")
            self.messages.append(
                Message(
                    role="tool",
                    content=result.model_content if result.success else f"Error: {result.error}",
                    tool_call_id=tool_call_id,
                    name=tool_name,
                )
            )

    async def call_model_streaming(
        self,
        context: StepContext,
        streaming_config: StreamingConfig | None = None,
    ) -> AsyncGenerator[StreamDelta, None]:
        """流式调用模型（阶段 2）。

        通过 AsyncGenerator 逐步产生 StreamDelta，同时发送流式事件到展示层。
        当流式失败且配置允许降级时，自动切换到非流式调用。

        Args:
            context: 步骤上下文
            streaming_config: 流式配置（用于判断是否允许降级）

        Yields:
            StreamDelta: 模型响应的增量数据
        """
        from agent.config.models import StreamingConfig

        # 获取流式配置，默认允许降级
        if streaming_config is None:
            streaming_config = StreamingConfig()

        # 发送流式开始事件
        await self._emit(
            AgentEvent(
                type=AgentEventType.STREAMING_STARTED,
                content="Streaming started",
                data={"step_id": context.step_id},
            )
        )

        # 重置累加器
        self.accumulator.reset()

        try:
            tool_list = list(self.tools.values())
            self.logger.log_request(
                messages=self.messages, tools=tool_list, step_id=context.step_id
            )

            # 迭代 LLM 流式响应
            async for delta in self.llm.stream(messages=self.messages, tools=tool_list):
                # 更新累加器
                self.accumulator.update_from_delta(delta)

                # 发送对应的流式事件
                if delta.content_delta is not None:
                    await self._emit(
                        AgentEvent(
                            type=AgentEventType.STREAMING_CONTENT_DELTA,
                            content=delta.content_delta,
                            data={"step_id": context.step_id},
                        )
                    )
                if delta.thinking_delta is not None:
                    await self._emit(
                        AgentEvent(
                            type=AgentEventType.STREAMING_THINKING_DELTA,
                            content=delta.thinking_delta,
                            data={"step_id": context.step_id},
                        )
                    )
                if delta.tool_calls_delta is not None:
                    await self._emit(
                        AgentEvent(
                            type=AgentEventType.STREAMING_TOOL_CALLS_DELTA,
                            content="",
                            data={
                                "step_id": context.step_id,
                                "tool_calls_delta": delta.tool_calls_delta,
                            },
                        )
                    )
                if delta.usage_delta is not None:
                    await self._emit(
                        AgentEvent(
                            type=AgentEventType.STREAMING_USAGE,
                            content="",
                            data={
                                "step_id": context.step_id,
                                "usage": delta.usage_delta.model_dump(),
                            },
                        )
                    )

                # 产出 delta
                yield delta

                # 如果遇到工具调用，打断流式输出
                if delta.finish_reason == "tool_calls" and self.accumulator.tool_calls:
                    break

            # 发送流式结束事件
            await self._emit(
                AgentEvent(
                    type=AgentEventType.STREAMING_FINISHED,
                    content="Streaming finished",
                    data={
                        "step_id": context.step_id,
                        "finish_reason": self.accumulator.finish_reason,
                        "has_tool_calls": bool(self.accumulator.tool_calls),
                    },
                )
            )

            # 记录日志
            self.logger.log_response(
                content=self.accumulator.content,
                thinking=self.accumulator.thinking,
                tool_calls=self.accumulator.tool_calls,
                finish_reason=self.accumulator.finish_reason,
                step_id=context.step_id,
            )

        except Exception as exc:
            # 发送流式错误事件
            await self._emit(
                AgentEvent(
                    type=AgentEventType.STREAMING_ERROR,
                    content=f"Streaming error: {str(exc)}",
                    data={"step_id": context.step_id, "error": str(exc)},
                )
            )
            raise

    async def finish_or_continue(
        self, context: StepContext, has_tool_calls: bool, stop_reason: StopReason | None = None
    ) -> bool:
        """阶段 6: 结束或继续。"""
        context.set_state(AgentState.COMPLETING)

        if stop_reason:
            context.stop_reason = stop_reason
            return False

        if context.stop_reason:
            return False

        if not has_tool_calls:
            context.stop_reason = StopReason.NORMAL
            return False

        return True

    async def run(
        self,
        cancel_event: asyncio.Event | None = None,
        event_handler: AgentEventHandler | None = None,
    ) -> str:
        """执行 Agent 主循环。"""
        self._cancel_event = cancel_event
        if event_handler is not None:
            self.event_handler = event_handler

        self.logger.start_new_run()
        log_file = self.logger.get_log_file_path()
        await self._emit(
            AgentEvent(
                type=AgentEventType.LOG_FILE,
                content=str(log_file) if log_file else "",
                data={"log_file": str(log_file) if log_file else None},
            )
        )

        step = 0
        final_result = ""

        while step < self.max_steps:
            context = await self.prepare_step(step)

            await self._emit(
                AgentEvent(
                    type=AgentEventType.STEP_STARTED,
                    content=f"Step {step + 1}/{self.max_steps}",
                    data={"step": step + 1, "max_steps": self.max_steps, "state": context.state.value},
                )
            )

            if context.stop_reason == StopReason.CANCELLED:
                final_result = await self._handle_cancelled()
                break

            response = await self.call_model(context)
            if response is None:
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.STEP_COMPLETED,
                        content=f"Step {step + 1} completed.",
                        data={"step": step + 1, "elapsed": context.duration_ms()},
                    )
                )
                final_result = await self._handle_error(context, context.error or "LLM call failed")
                break

            if not response.content and not response.tool_calls:
                self.logger.log_event("warning", f"[AGENT] Step {step}: EMPTY_RESPONSE from LLM, injecting retry nudge")
                self.messages.append(Message(
                    role="user",
                    content="你上一轮没有做出任何有意义的内容输出。请继续执行未完成的任务。你有可用的工具——请实际调用它们，不要停顿。",
                ))
                step += 1
                continue

            await self.commit_assistant_message(context, response)

            if not response.tool_calls:
                should_continue = await self.finish_or_continue(context, False)
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.STEP_COMPLETED,
                        content=f"Step {step + 1} completed.",
                        data={"step": step + 1, "elapsed": context.duration_ms()},
                    )
                )
                if not should_continue:
                    final_result = await self._handle_done(context, response.content)
                    break

            tool_results = await self.execute_tool_calls(context, response.tool_calls)
            await self.commit_tool_results(context, tool_results, response.tool_calls)
            should_continue = await self.finish_or_continue(context, True)

            await self._emit(
                AgentEvent(
                    type=AgentEventType.STEP_COMPLETED,
                    content=f"Step {step + 1} completed.",
                    data={"step": step + 1, "elapsed": context.duration_ms()},
                )
            )

            if context.stop_reason:
                final_result = await self._handle_stop(context)
                break

            if not should_continue:
                final_result = await self._handle_done(context, response.content)
                break

            step += 1
        else:
            final_result = await self._handle_max_steps(step)

        if self._current_turn is not None:
            stop_reason = self._step_context.stop_reason.value if self._step_context and self._step_context.stop_reason else None
            self._current_turn.complete(final_response=final_result, stop_reason=stop_reason)

        # 持久化会话消息
        self._persist_messages()

        self.logger.finalize_run()
        return final_result

    async def run_streaming(
        self,
        cancel_event: asyncio.Event | None = None,
        event_handler: AgentEventHandler | None = None,
        streaming_config: StreamingConfig | None = None,
    ) -> str:
        """执行带流式事件的 Agent 主循环。"""
        self._cancel_event = cancel_event
        if event_handler is not None:
            self.event_handler = event_handler

        self.logger.start_new_run()
        log_file = self.logger.get_log_file_path()
        await self._emit(
            AgentEvent(
                type=AgentEventType.LOG_FILE,
                content=str(log_file) if log_file else "",
                data={"log_file": str(log_file) if log_file else None},
            )
        )

        step = 0
        final_result = ""

        while step < self.max_steps:
            context = await self.prepare_step(step)

            await self._emit(
                AgentEvent(
                    type=AgentEventType.STEP_STARTED,
                    content=f"Step {step + 1}/{self.max_steps}",
                    data={"step": step + 1, "max_steps": self.max_steps, "state": context.state.value},
                )
            )

            if context.stop_reason == StopReason.CANCELLED:
                final_result = await self._handle_cancelled()
                break

            try:
                async for _ in self.call_model_streaming(context, streaming_config=streaming_config):
                    pass
            except Exception as exc:
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.STEP_COMPLETED,
                        content=f"Step {step + 1} completed.",
                        data={"step": step + 1, "elapsed": context.duration_ms()},
                    )
                )
                final_result = await self._handle_error(context, str(exc))
                break

            response = LLMResponse(
                content=self.accumulator.content,
                thinking=self.accumulator.thinking or None,
                tool_calls=self.accumulator.tool_calls or None,
                finish_reason=self.accumulator.finish_reason or "stop",
                usage=self.accumulator.usage,
            )

            if not response.content and not response.tool_calls:
                self.logger.log_event("warning", f"[AGENT] Step {step}: EMPTY_RESPONSE from LLM, injecting retry nudge")
                self.messages.append(Message(
                    role="user",
                    content="你上一轮没有做出任何有意义的内容输出。请继续执行未完成的任务。你有可用的工具——请实际调用它们，不要停顿。",
                ))
                step += 1
                continue

            await self.commit_assistant_message(context, response, emit_events=False)

            if not response.tool_calls:
                should_continue = await self.finish_or_continue(context, False)
                await self._emit(
                    AgentEvent(
                        type=AgentEventType.STEP_COMPLETED,
                        content=f"Step {step + 1} completed.",
                        data={"step": step + 1, "elapsed": context.duration_ms()},
                    )
                )
                if not should_continue:
                    final_result = await self._handle_done(context, response.content)
                    break

            tool_results = await self.execute_tool_calls(context, response.tool_calls)
            await self.commit_tool_results(context, tool_results, response.tool_calls)
            should_continue = await self.finish_or_continue(context, True)

            await self._emit(
                AgentEvent(
                    type=AgentEventType.STEP_COMPLETED,
                    content=f"Step {step + 1} completed.",
                    data={"step": step + 1, "elapsed": context.duration_ms()},
                )
            )

            if context.stop_reason:
                final_result = await self._handle_stop(context)
                break

            if not should_continue:
                final_result = await self._handle_done(context, response.content)
                break

            step += 1
        else:
            final_result = await self._handle_max_steps(step)

        if self._current_turn is not None:
            stop_reason = self._step_context.stop_reason.value if self._step_context and self._step_context.stop_reason else None
            self._current_turn.complete(final_response=final_result, stop_reason=stop_reason)

        self._persist_messages()
        self.logger.finalize_run()
        return final_result

    def _iter_message_content(self) -> list[str]:
        """提取消息文本片段用于 token 估算。"""
        contents: list[str] = []
        for msg in self.messages:
            if isinstance(msg.content, str):
                contents.append(msg.content)
            elif isinstance(msg.content, list):
                for block in msg.content:
                    if isinstance(block, dict):
                        contents.append(str(block))

            if msg.thinking:
                contents.append(msg.thinking)

            if msg.tool_calls:
                contents.append(str(msg.tool_calls))

        return contents

    def _estimate_tokens(self) -> int:
        """估算消息历史 token 数量。"""
        try:
            encoding = tiktoken.get_encoding("cl100k_base")
        except Exception:
            return self._estimate_tokens_fallback()

        total_tokens = 0
        for content in self._iter_message_content():
            total_tokens += len(encoding.encode(content))
        total_tokens += len(self.messages) * 4
        return total_tokens

    def _estimate_tokens_fallback(self) -> int:
        """备用 token 估算方法。"""
        total_chars = sum(len(c) for c in self._iter_message_content())
        return int(total_chars / 2.5)

    async def _summarize_messages(self) -> None:
        """在超出 token 上限时压缩消息历史。"""
        if self._skip_next_token_check:
            self._skip_next_token_check = False
            return

        estimated_tokens = self._estimate_tokens()
        await self._emit(
            AgentEvent(
                type=AgentEventType.SUMMARY_STARTED,
                content="Message history summarization started.",
                data={"estimated_tokens": estimated_tokens, "token_limit": self.token_limit},
            )
        )

        user_indices = [i for i, msg in enumerate(self.messages) if msg.role == "user" and i > 0]
        if len(user_indices) < 1:
            await self._emit(
                AgentEvent(
                    type=AgentEventType.SUMMARY_COMPLETED,
                    content="Insufficient messages, cannot summarize.",
                    data={"success": False, "reason": "insufficient_messages"},
                )
            )
            return

        new_messages = [self.messages[0]]
        summary_count = 0

        for i, user_idx in enumerate(user_indices):
            new_messages.append(self.messages[user_idx])
            next_user_idx = user_indices[i + 1] if i < len(user_indices) - 1 else len(self.messages)
            execution_messages = self.messages[user_idx + 1 : next_user_idx]

            if execution_messages:
                summary_text = await self._create_summary(execution_messages, i + 1)
                if summary_text:
                    new_messages.append(Message(role="user", content=f"[Assistant Execution Summary]\n\n{summary_text}"))
                    summary_count += 1

        self.messages = new_messages
        self._skip_next_token_check = True
        new_tokens = self._estimate_tokens()

        await self._emit(
            AgentEvent(
                type=AgentEventType.SUMMARY_COMPLETED,
                content="Message history summarization completed.",
                data={
                    "success": True,
                    "old_tokens": estimated_tokens,
                    "new_tokens": new_tokens,
                    "summary_count": summary_count,
                },
            )
        )

    async def _create_summary(self, messages: list[Message], round_num: int) -> str:
        """为一轮执行生成摘要。"""
        if not messages:
            return ""

        summary_content = f"Round {round_num} execution process:\n\n"
        for msg in messages:
            if msg.role == "assistant":
                content_text = msg.content if isinstance(msg.content, str) else str(msg.content)
                summary_content += f"Assistant: {content_text}\n"
                if msg.tool_calls:
                    tool_names = [tc.function.name for tc in msg.tool_calls]
                    summary_content += f"  -> Called tools: {', '.join(tool_names)}\n"
            elif msg.role == "tool":
                result_preview = msg.content if isinstance(msg.content, str) else str(msg.content)
                summary_content += f"  -> Tool returned: {result_preview}...\n"

        try:
            summary_prompt = f"""Please provide a concise summary of the following Agent execution process:

{summary_content}

Requirements:
1. Focus on what tasks were completed and which tools were called
2. Keep key execution results and important findings
3. Be concise and clear, within 1000 words
4. Use English
5. Do not include "user" related content, only summarize the Agent's execution process"""

            response = await self.llm.generate(
                messages=[
                    Message(role="system", content="You are an assistant skilled at summarizing Agent execution processes."),
                    Message(role="user", content=summary_prompt),
                ]
            )
            return response.content
        except Exception as exc:
            await self._emit(
                AgentEvent(
                    type=AgentEventType.ERROR,
                    content=f"Summary generation failed for round {round_num}: {exc}",
                    data={"stage": "summary", "round": round_num, "error": str(exc)},
                )
            )
            return summary_content

    def _cleanup_incomplete_messages(self) -> int:
        """移除未完成的助手消息及其部分工具结果。"""
        last_assistant_idx = -1
        for i in range(len(self.messages) - 1, -1, -1):
            if self.messages[i].role == "assistant":
                last_assistant_idx = i
                break

        if last_assistant_idx == -1:
            return 0

        removed_count = len(self.messages) - last_assistant_idx
        if removed_count > 0:
            self.messages = self.messages[:last_assistant_idx]
        return removed_count

    async def _handle_cancelled(self) -> str:
        """处理取消状态。"""
        cancel_msg = "Task cancelled by user."
        removed_count = self._cleanup_incomplete_messages()
        await self._emit(AgentEvent(type=AgentEventType.CANCELLED, content=cancel_msg, data={"cleaned_messages": removed_count}))
        await self._emit(AgentEvent(type=AgentEventType.DONE, content=cancel_msg, data={"success": False}))
        return cancel_msg

    async def _handle_error(self, context: StepContext, error_msg: str) -> str:
        """处理错误状态。"""
        await self._emit(AgentEvent(type=AgentEventType.ERROR, content=error_msg, data={"stage": "llm"}))
        await self._emit(AgentEvent(type=AgentEventType.DONE, content=error_msg, data={"success": False}))
        self._record_recovery_point(context, recovery_point="error", reason="llm_error")
        return error_msg

    async def _handle_stop(self, context: StepContext) -> str:
        """处理停止状态。"""
        reason = context.stop_reason or StopReason.ERROR
        message = f"Task stopped: {reason.value}"
        await self._emit(AgentEvent(type=AgentEventType.ERROR, content=message, data={"stop_reason": reason.value}))
        await self._emit(AgentEvent(type=AgentEventType.DONE, content=message, data={"success": False}))
        self._record_recovery_point(context, recovery_point="stopped", reason=reason.value)
        return message

    async def _handle_max_steps(self, steps: int) -> str:
        """处理达到最大步数。"""
        error_msg = f"Task couldn't be completed after {steps} steps."
        await self._emit(AgentEvent(type=AgentEventType.ERROR, content=error_msg, data={"stage": "max_steps"}))
        await self._emit(AgentEvent(type=AgentEventType.DONE, content=error_msg, data={"success": False}))
        return error_msg

    async def _handle_done(self, context: StepContext, content: str) -> str:
        """处理正常完成。"""
        await self._emit(AgentEvent(type=AgentEventType.DONE, content=content, data={"success": True}))
        self._record_recovery_point(context, recovery_point="completed", reason="done")
        return content

    def get_history(self) -> list[Message]:
        """返回消息历史副本。"""
        return self.messages.copy()

    def estimate_tokens(self) -> int:
        """对外暴露 token 估算。"""
        return self._estimate_tokens()

    # === 会话持久化钩子 ===

    def set_session_store(self, store: SessionStore, session_manager: SessionManager | None = None) -> None:
        """设置会话存储和会话管理器

        Args:
            store: 会话存储实例
            session_manager: 会话管理器（用于元数据同步更新）
        """
        self._session_store = store
        self._session_manager = session_manager

    def load_messages_from_store(self) -> list[Message] | None:
        """从会话存储加载消息

        Returns:
            加载的消息列表，如果无存储则返回 None
        """
        if self._session_store is None:
            return None

        try:
            messages = self._session_store.load_messages()
            return messages
        except Exception:
            return None

    def _persist_messages(self) -> None:
        """持久化当前消息到会话存储并更新元数据"""
        if self._session_store is None:
            return

        try:
            self._session_store.save_messages(self.messages)
            # 同时更新元数据（message_count 和 updated_at）
            if self._session_manager is not None:
                self._session_manager.persist_current(self.messages, self.estimate_tokens())
        except Exception as exc:
            self.logger.log("warning", f"Failed to persist session messages: {exc}")

    def add_user_message(self, content: str) -> Message:
        """添加用户消息并自动持久化

        Args:
            content: 消息内容

        Returns:
            创建的 Message 对象
        """
        message = Message(role="user", content=content)
        self.messages.append(message)
        self._persist_messages()
        return message

    def set_messages(self, messages: list[Message]) -> None:
        """设置消息历史（用于恢复会话）

        Args:
            messages: 消息列表
        """
        self.messages = messages
