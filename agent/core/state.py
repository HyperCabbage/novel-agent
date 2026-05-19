"""Agent 运行时状态枚举定义。"""

from enum import Enum


class AgentState(str, Enum):
    """Agent 执行状态枚举。

    描述 Agent 主循环中的各个执行阶段。
    """

    IDLE = "idle"  # 初始空闲状态，Agent 尚未开始执行
    PREPARING = "preparing"  # 准备步骤阶段，检查取消、token 预算
    CALLING_MODEL = "calling_model"  # 调用 LLM 生成响应
    EXECUTING_TOOLS = "executing_tools"  # 执行工具调用阶段
    COMPLETING = "completing"  # 完成阶段，判断是否继续或结束
    CANCELLED = "cancelled"  # 用户取消状态
    ERROR = "error"  # 错误状态
    DONE = "done"  # 正常完成状态


class StopReason(str, Enum):
    """执行停止原因枚举。

    描述 Agent 循环终止的原因。
    """

    NORMAL = "normal"  # 正常完成，无 tool_calls
    MAX_STEPS = "max_steps"  # 达到最大步数限制
    CANCELLED = "cancelled"  # 用户主动取消
    CONSECUTIVE_FAILURES = "consecutive_failures"  # 连续失败超过阈值
    LOOP_DETECTED = "loop_detected"  # 检测到循环调用模式
    EMPTY_RESPONSE = "empty_response"  # 模型返回空响应且无工具调用
    TOKEN_BUDGET_EXCEEDED = "token_budget_exceeded"  # Token 预算超限
    POLICY_DENIED = "policy_denied"  # 策略引擎拒绝执行
    ERROR = "error"  # 未知错误