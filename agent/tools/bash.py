"""带后台进程管理与安全检查的命令执行工具。"""

from __future__ import annotations

import asyncio
import platform
import re
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from pydantic import Field, model_validator

from agent.core.interfaces import Tool, ToolResult
from agent.tools.metadata import RiskLevel, ToolCategory, ToolMetadata, ToolSource


class BashOutputResult(ToolResult):
    """带标准输出、标准错误和退出码的命令执行结果。"""

    stdout: str = Field(description="The command's standard output")
    stderr: str = Field(description="The command's standard error output")
    exit_code: int = Field(description="The command's exit code")
    bash_id: str | None = Field(default=None, description="Shell process ID (only when run_in_background=True)")

    @model_validator(mode="after")
    def format_content(self) -> BashOutputResult:
        """根据输出内容自动生成展示文本。"""
        output = ""
        if self.stdout:
            output += self.stdout
        if self.stderr:
            output += f"\n[stderr]:\n{self.stderr}"
        if self.bash_id:
            output += f"\n[bash_id]:\n{self.bash_id}"
        if self.exit_code:
            output += f"\n[exit_code]:\n{self.exit_code}"
        self.content = output or "(no output)"
        return self


@dataclass
class BackgroundShell:
    """后台命令进程状态。"""

    bash_id: str
    command: str
    process: asyncio.subprocess.Process
    start_time: float
    output_lines: list[str] = field(default_factory=list)
    last_read_index: int = 0
    status: str = "running"
    exit_code: int | None = None

    def add_output(self, line: str) -> None:
        """追加一行输出。"""
        self.output_lines.append(line)

    def get_new_output(self, filter_pattern: str | None = None) -> list[str]:
        """读取上次读取后的新增输出。"""
        new_lines = self.output_lines[self.last_read_index :]
        self.last_read_index = len(self.output_lines)
        if filter_pattern:
            try:
                pattern = re.compile(filter_pattern)
            except re.error:
                return new_lines
            return [line for line in new_lines if pattern.search(line)]
        return new_lines

    def update_status(self, *, status: str, exit_code: int | None = None) -> None:
        """更新进程状态。"""
        self.status = status
        self.exit_code = exit_code

    async def terminate(self) -> None:
        """终止后台进程。"""
        if self.process.returncode is None:
            try:
                self.process.terminate()
                await asyncio.wait_for(self.process.wait(), timeout=5)
            except asyncio.TimeoutError:
                self.process.kill()
                with suppress(Exception):
                    await self.process.wait()
            except ProcessLookupError:
                pass
        self.update_status(status="terminated", exit_code=self.process.returncode)


class BashStateStore:
    """后台命令状态容器。"""

    def __init__(self) -> None:
        self._session_map: dict[str, BackgroundShell] = {}
        self._monitors_by_id: dict[str, asyncio.Task[None]] = {}

    def add(self, shell: BackgroundShell) -> None:
        """登记后台进程。"""
        self._session_map[shell.bash_id] = shell

    def get(self, bash_id: str) -> BackgroundShell | None:
        """按 ID 获取后台进程。"""
        return self._session_map.get(bash_id)

    def list_ids(self) -> list[str]:
        """返回当前可用的后台进程 ID。"""
        return list(self._session_map.keys())

    def _remove(self, bash_id: str) -> None:
        """移除后台进程记录。"""
        self._session_map.pop(bash_id, None)

    def start_monitor(self, shell: BackgroundShell) -> None:
        """启动后台输出监控。"""

        async def monitor() -> None:
            try:
                process = shell.process
                stdout = process.stdout
                if stdout is None:
                    shell.add_output("Monitor error: stdout pipe is unavailable")
                    shell.update_status(status="error", exit_code=-1)
                    return

                while True:
                    line = await stdout.readline()
                    if not line:
                        break
                    shell.add_output(line.decode("utf-8", errors="replace").rstrip("\n"))

                returncode = await process.wait()
                if shell.status == "terminated":
                    shell.update_status(status="terminated", exit_code=returncode)
                else:
                    shell.update_status(
                        status="completed" if returncode == 0 else "failed",
                        exit_code=returncode,
                    )
            except Exception as exc:
                shell.add_output(f"Monitor error: {exc}")
                shell.update_status(status="error", exit_code=-1)
            finally:
                self._monitors_by_id.pop(shell.bash_id, None)

        self._monitors_by_id[shell.bash_id] = asyncio.create_task(monitor())

    def _cancel_monitor(self, bash_id: str) -> None:
        """取消后台监控任务。"""
        task = self._monitors_by_id.pop(bash_id, None)
        if task and not task.done():
            task.cancel()

    async def terminate(self, bash_id: str) -> BackgroundShell:
        """终止指定后台进程。"""
        shell = self.get(bash_id)
        if shell is None:
            raise ValueError(f"Shell not found: {bash_id}")
        try:
            await shell.terminate()
        finally:
            self._cancel_monitor(bash_id)
            self._remove(bash_id)
        return shell

    async def cleanup_all(self) -> None:
        """清理所有后台进程。"""
        for bash_id in list(self._session_map.keys()):
            with suppress(Exception):
                await self.terminate(bash_id)
        for bash_id in list(self._monitors_by_id.keys()):
            self._cancel_monitor(bash_id)


def detect_dangerous_command(command: str, *, is_windows: bool) -> str | None:
    """检测高风险命令。"""
    normalized = " ".join(command.lower().split())
    if is_windows:
        if "remove-item" in normalized and "-recurse" in normalized and "-force" in normalized:
            return "recursive forced removal is blocked"
        if normalized.startswith("del ") and "/s" in normalized and "/q" in normalized:
            return "recursive delete is blocked"
        if any(token in normalized for token in ("format ", "shutdown ", "restart-computer", "stop-computer")):
            return "system-destructive command is blocked"
    else:
        if "rm -rf /" in normalized or "rm -fr /" in normalized:
            return "recursive delete from root is blocked"
        if any(token in normalized for token in ("mkfs", "shutdown", "reboot", "poweroff")):
            return "system-destructive command is blocked"
    return None


class BashTool(Tool):
    """以前台或后台方式执行命令。"""

    def __init__(self, workspace_dir: str | None = None, state: BashStateStore | None = None):
        self.is_windows = platform.system() == "Windows"
        self.shell_name = "PowerShell" if self.is_windows else "bash"
        self.workspace_dir = workspace_dir
        self.state = state or BashStateStore()

    @property
    def name(self) -> str:
        return "bash"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.SHELL,
            risk_level=RiskLevel.SHELL,
            requires_approval=True,
            timeout_seconds=120,
        )

    @property
    def description(self) -> str:
        shell_examples = {
            "Windows": """Execute PowerShell commands in foreground or background.

This tool runs real local commands. It is not an OS-level sandbox. For terminal operations like git, npm, docker, etc. DO NOT use for file operations - use specialized tools.

Parameters:
  - command (required): PowerShell command to execute
  - timeout (optional): Timeout in seconds (default: 120, max: 600) for foreground commands
  - run_in_background (optional): Set true for long-running commands (servers, etc.)

Tips:
  - Quote file paths with spaces: cd "My Documents"
  - Chain dependent commands with semicolon: git add . ; git commit -m "msg"
  - Use absolute paths instead of cd when possible
  - For background commands, monitor with bash_output and terminate with bash_kill

Examples:
  - git status
  - npm test
  - python -m http.server 8080 (with run_in_background=true)""",
            "Unix": """Execute bash commands in foreground or background.

This tool runs real local commands. It is not an OS-level sandbox. For terminal operations like git, npm, docker, etc. DO NOT use for file operations - use specialized tools.

Parameters:
  - command (required): Bash command to execute
  - timeout (optional): Timeout in seconds (default: 120, max: 600) for foreground commands
  - run_in_background (optional): Set true for long-running commands (servers, etc.)

Tips:
  - Quote file paths with spaces: cd "My Documents"
  - Chain dependent commands with &&: git add . && git commit -m "msg"
  - Use absolute paths instead of cd when possible
  - For background commands, monitor with bash_output and terminate with bash_kill

Examples:
  - git status
  - npm test
  - python3 -m http.server 8080 (with run_in_background=true)""",
        }
        return shell_examples["Windows"] if self.is_windows else shell_examples["Unix"]

    @property
    def parameters(self) -> dict[str, Any]:
        cmd_desc = f"The {self.shell_name} command to execute. Quote file paths with spaces using double quotes."
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": cmd_desc,
                },
                "timeout": {
                    "type": "integer",
                    "description": "Optional: Timeout in seconds (default: 120, max: 600). Only applies to foreground commands.",
                    "default": 120,
                },
                "run_in_background": {
                    "type": "boolean",
                    "description": "Optional: Set to true to run the command in the background. Use this for long-running commands like servers. You can monitor output using bash_output tool.",
                    "default": False,
                },
            },
            "required": ["command"],
        }

    async def cleanup_all(self) -> None:
        """清理当前实例持有的后台进程。"""
        await self.state.cleanup_all()

    async def execute(
        self,
        command: str,
        timeout: int = 120,
        run_in_background: bool = False,
    ) -> ToolResult:
        """执行命令。"""
        timeout = max(1, min(timeout, 600))

        danger_reason = detect_dangerous_command(command, is_windows=self.is_windows)
        if danger_reason:
            return BashOutputResult(
                success=False,
                error=f"Dangerous command blocked: {danger_reason}",
                stdout="",
                stderr=danger_reason,
                exit_code=-1,
            )

        try:
            if run_in_background:
                return await self._run_background(command=command)
            return await self._run_foreground(command=command, timeout=timeout)
        except OSError as exc:
            return BashOutputResult(
                success=False,
                error=f"Failed to create process: {exc}",
                stdout="",
                stderr=str(exc),
                exit_code=-1,
            )
        except Exception as exc:
            return BashOutputResult(
                success=False,
                error=str(exc),
                stdout="",
                stderr=str(exc),
                exit_code=-1,
            )

    async def _run_background(self, *, command: str) -> BashOutputResult:
        """以后台模式运行命令。"""
        bash_id = str(uuid.uuid4())[:8]
        if self.is_windows:
            process = await asyncio.create_subprocess_exec(
                "powershell.exe",
                "-NoProfile",
                "-Command",
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=self.workspace_dir,
            )
        else:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=self.workspace_dir,
            )

        shell = BackgroundShell(
            bash_id=bash_id,
            command=command,
            process=process,
            start_time=time.time(),
        )
        self.state.add(shell)
        self.state.start_monitor(shell)
        return BashOutputResult(
            success=True,
            stdout=f"Background command started with ID: {bash_id}",
            stderr="",
            exit_code=0,
            bash_id=bash_id,
        )

    async def _run_foreground(self, *, command: str, timeout: int) -> BashOutputResult:
        """以前台模式运行命令。"""
        if self.is_windows:
            process = await asyncio.create_subprocess_exec(
                "powershell.exe",
                "-NoProfile",
                "-Command",
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.workspace_dir,
            )
        else:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.workspace_dir,
            )

        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            process.kill()
            with suppress(Exception):
                await process.wait()
            error_msg = f"Command timed out after {timeout} seconds"
            return BashOutputResult(
                success=False,
                error=error_msg,
                stdout="",
                stderr=error_msg,
                exit_code=-1,
            )

        stdout_text = stdout.decode("utf-8", errors="replace")
        stderr_text = stderr.decode("utf-8", errors="replace")
        success = process.returncode == 0
        error = None
        if not success:
            error = f"Command failed with exit code {process.returncode}"
            if stderr_text:
                error += f"\n{stderr_text.strip()}"
        return BashOutputResult(
            success=success,
            error=error,
            stdout=stdout_text,
            stderr=stderr_text,
            exit_code=process.returncode or 0,
        )


class BashOutputTool(Tool):
    """读取后台命令输出。"""

    def __init__(self, state: BashStateStore | None = None):
        self.state = state or BashStateStore()

    @property
    def name(self) -> str:
        return "bash_output"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.SHELL,
            risk_level=RiskLevel.READONLY,
            requires_approval=False,
            timeout_seconds=30,
        )

    @property
    def description(self) -> str:
        return """Retrieves output from a running or completed background bash shell.

        - Takes a bash_id parameter identifying the shell
        - Always returns only new output since the last check
        - Returns stdout and stderr output along with shell status
        - Supports optional regex filtering to show only lines matching a pattern
        - Use this tool when you need to monitor or check the output of a long-running shell
        - Shell IDs can be found using the bash tool with run_in_background=true
        """

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "bash_id": {
                    "type": "string",
                    "description": "The ID of the background shell to retrieve output from.",
                },
                "filter_str": {
                    "type": "string",
                    "description": "Optional regular expression used to filter output lines.",
                },
            },
            "required": ["bash_id"],
        }

    async def execute(self, bash_id: str, filter_str: str | None = None) -> BashOutputResult:
        """读取后台命令的新输出。"""
        shell = self.state.get(bash_id)
        if shell is None:
            available_ids = self.state.list_ids()
            return BashOutputResult(
                success=False,
                error=f"Shell not found: {bash_id}. Available: {available_ids or 'none'}",
                stdout="",
                stderr="",
                exit_code=-1,
            )

        new_lines = shell.get_new_output(filter_pattern=filter_str)
        return BashOutputResult(
            success=True,
            stdout="\n".join(new_lines) if new_lines else "",
            stderr="",
            exit_code=shell.exit_code if shell.exit_code is not None else 0,
            bash_id=bash_id,
        )


class BashKillTool(Tool):
    """终止后台命令进程。"""

    def __init__(self, state: BashStateStore | None = None):
        self.state = state or BashStateStore()

    @property
    def name(self) -> str:
        return "bash_kill"

    @property
    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
            source=ToolSource.BUILTIN,
            category=ToolCategory.SHELL,
            risk_level=RiskLevel.SHELL,
            requires_approval=True,
            timeout_seconds=30,
        )

    @property
    def description(self) -> str:
        return """Kills a running background bash shell by its ID."""

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "bash_id": {
                    "type": "string",
                    "description": "The ID of the background shell to terminate.",
                },
            },
            "required": ["bash_id"],
        }

    async def execute(self, bash_id: str) -> BashOutputResult:
        """终止后台命令进程。"""
        shell = self.state.get(bash_id)
        if shell is None:
            available_ids = self.state.list_ids()
            return BashOutputResult(
                success=False,
                error=f"Shell not found: {bash_id}. Available: {available_ids or 'none'}",
                stdout="",
                stderr="",
                exit_code=-1,
            )

        remaining_lines = shell.get_new_output()
        try:
            shell = await self.state.terminate(bash_id)
        except ValueError as exc:
            available_ids = self.state.list_ids()
            return BashOutputResult(
                success=False,
                error=f"{exc}. Available: {available_ids or 'none'}",
                stdout="",
                stderr=str(exc),
                exit_code=-1,
            )

        return BashOutputResult(
            success=True,
            stdout="\n".join(remaining_lines) if remaining_lines else "",
            stderr="",
            exit_code=shell.exit_code if shell.exit_code is not None else 0,
            bash_id=bash_id,
        )
