"""流式输出累加器，用于聚合模型响应。"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent.core.types import FunctionCall, Message, StreamDelta, TokenUsage, ToolCall


@dataclass
class AssistantAccumulator:
    """聚合模型响应的累加器。

    用于流式输出场景，逐步接收模型的增量（delta）并聚合为完整消息。

    Attributes:
        content: 累积的内容文本
        thinking: 累积的思考/推理过程
        tool_calls: 累积的工具调用列表
        finish_reason: 完成原因（如 stop、tool_calls 等）
        usage: Token 使用量统计
        _tool_call_buffer: 工具调用增量缓冲区
        _thinking_started: 思考是否已开始
    """

    content: str = ""  # 累积的内容
    thinking: str = ""  # 累积的思考
    tool_calls: list[ToolCall] = field(default_factory=list)  # 累积的工具调用
    finish_reason: str | None = None  # 完成原因
    usage: TokenUsage | None = None  # token 使用量

    # 流式状态
    _tool_call_buffer: list[dict] = field(default_factory=list)
    _thinking_started: bool = False

    def update_content(self, delta: str) -> None:
        """追加内容增量。

        Args:
            delta: 内容增量字符串
        """
        self.content += delta

    def update_thinking(self, delta: str) -> None:
        """追加思考增量。

        Args:
            delta: 思考增量字符串
        """
        self.thinking += delta
        self._thinking_started = True

    def update_tool_calls(self, delta: list[dict]) -> None:
        """追加工具调用增量。

        支持两种格式：
        1. 增量更新：包含 index 字段，表示更新指定索引
        2. 整体追加：不包含 index 字段，直接追加到列表末尾

        Args:
            delta: 工具调用增量列表
        """
        for item in delta:
            if item.get("index") is not None:
                # 增量更新，替换或追加
                idx = item["index"]
                while len(self.tool_calls) <= idx:
                    self.tool_calls.append(
                        ToolCall(
                            id="",
                            type="function",
                            function=FunctionCall(name="", arguments={}),
                        )
                    )
                if "function" in item:
                    func = item["function"]
                    if "name" in func:
                        self.tool_calls[idx].function.name = func["name"]
                    if "arguments" in func:
                        self.tool_calls[idx].function.arguments = func["arguments"]
                if "id" in item:
                    self.tool_calls[idx].id = item["id"]
            else:
                # 整体追加
                self.tool_calls.append(
                    ToolCall(
                        id=item.get("id", ""),
                        type="function",
                        function=FunctionCall(
                            name=item.get("function", {}).get("name", ""),
                            arguments=item.get("function", {}).get("arguments", {}),
                        ),
                    )
                )

    def update_usage(self, usage: TokenUsage) -> None:
        """更新 token 使用量。

        Args:
            usage: Token 使用量
        """
        self.usage = usage

    def update_finish_reason(self, reason: str) -> None:
        """更新完成原因。

        Args:
            reason: 完成原因字符串
        """
        self.finish_reason = reason

    def update_from_delta(self, delta: StreamDelta) -> None:
        """从 StreamDelta 更新累加器。

        统一入口，根据 delta 类型分发到对应的更新方法。

        Args:
            delta: 流式增量数据
        """
        if delta.content_delta is not None:
            self.update_content(delta.content_delta)
        if delta.thinking_delta is not None:
            self.update_thinking(delta.thinking_delta)
        if delta.tool_calls_delta is not None:
            self.update_tool_calls(delta.tool_calls_delta)
        if delta.usage_delta is not None:
            self.update_usage(delta.usage_delta)
        if delta.finish_reason is not None:
            self.update_finish_reason(delta.finish_reason)

    def build_message(self) -> Message:
        """构建完整的 assistant message。

        Returns:
            包含所有累积内容的 Message 对象
        """
        return Message(
            role="assistant",
            content=self.content,
            thinking=self.thinking if self.thinking else None,
            tool_calls=self.tool_calls if self.tool_calls else None,
        )

    def reset(self) -> None:
        """重置累加器状态。"""
        self.content = ""
        self.thinking = ""
        self.tool_calls = []
        self.finish_reason = None
        self.usage = None
        self._tool_call_buffer = []
        self._thinking_started = False

    @property
    def has_content(self) -> bool:
        """检查是否有任何内容。

        Returns:
            True 如果有内容、思考或工具调用
        """
        return bool(self.content or self.thinking or self.tool_calls)
