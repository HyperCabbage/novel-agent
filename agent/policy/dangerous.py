"""危险命令检测。"""

from __future__ import annotations

import re
from pathlib import PureWindowsPath

DANGEROUS_PATTERNS: list[list[str]] = [
    ["rm", "-rf"],
    ["rm", "-r", "-f"],
    ["rm", "-f", "-r"],
    ["rm", "-rf", "/"],
    ["rm", "-rf", "."],
    ["del", "/f", "/q", "/s"],
    ["del", "/f", "/q", "*"],
    ["rmdir", "/s", "/q"],
    ["mkfs"],
    ["mkfs.ext4"],
    ["mkfs.xfs"],
    ["dd"],
    ["curl"],
    ["wget"],
    ["ssh"],
    ["nc", "-e"],
    ["nc", "-c"],
    ["bash", "-i"],
    ["exec"],
    ["eval"],
    ["chmod", "-R", "777"],
    ["chown", "-R"],
    ["shutdown"],
    ["reboot"],
    ["halt"],
    ["poweroff"],
    ["init", "0"],
    ["init", "6"],
]

FORK_BOMB_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r":\(\)\s*\{\s*:\|:\s*&\s*\}"),
    re.compile(r"fork\s*\(\)\s*\{\s*fork\s*\|\s*fork\s*&\s*\}"),
    re.compile(r":\{\s*:\|\s*:\s*&\s*\}"),
    re.compile(r"func\s*\(\)\s*\{\s*func\s*\|\s*func\s*&\s*\}"),
]

SYSTEM_DIRS: set[str] = {
    "/etc",
    "/sys",
    "/proc",
    "/boot",
    "/var",
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
    "/dev",
    "/run",
    "/tmp",
    "/root",
    "/System",
    "/Applications",
    "/Library",
    "/usr/bin",
    "/usr/sbin",
    "/usr/local",
    "C:\\Windows",
    "C:\\Program Files",
    "C:\\Program Files (x86)",
    "C:\\System32",
    "C:\\Boot",
    "C:\\Recovery",
    "D:\\",
    "D:\\Windows",
}

DANGEROUS_PATH_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^/etc(?:/|$)"),
    re.compile(r"^/sys(?:/|$)"),
    re.compile(r"^/proc(?:/|$)"),
    re.compile(r"^/boot(?:/|$)"),
    re.compile(r"^/var(?:/|$)"),
    re.compile(r"^/root(?:/|$)"),
    re.compile(r"^C:\\Windows(?:\\|$)", re.IGNORECASE),
    re.compile(r"^C:\\Program Files(?:\\|$)", re.IGNORECASE),
    re.compile(r"^C:\\Program Files \(x86\)(?:\\|$)", re.IGNORECASE),
    re.compile(r"^C:\\System32(?:\\|$)", re.IGNORECASE),
    re.compile(r"^C:\\Boot(?:\\|$)", re.IGNORECASE),
]


def matches_prefix(cmd: list[str], pattern: list[str]) -> bool:
    """检查命令是否匹配前缀模式。"""
    if len(cmd) < len(pattern):
        return False
    return all(cmd[index] == pattern[index] for index in range(len(pattern)))


def is_dangerous_command(command: list[str] | None) -> bool:
    """检测是否为危险命令。"""
    if not command:
        return False

    for pattern in DANGEROUS_PATTERNS:
        if matches_prefix(command, pattern):
            return True

    if _is_fork_bomb(command):
        return True

    return contains_system_path(command)


def _is_fork_bomb(command: list[str]) -> bool:
    """检测是否为 fork bomb。"""
    return any(pattern.search(" ".join(command)) for pattern in FORK_BOMB_PATTERNS)


def contains_system_path(command: list[str] | None) -> bool:
    """检测命令是否访问系统路径。"""
    if not command:
        return False

    for token in command[1:]:
        normalized = _normalize_path_token(token)
        if normalized is None:
            continue
        if _matches_system_path(normalized):
            return True

    return False


def _normalize_path_token(token: str) -> str | None:
    """提取参数中的路径部分。"""
    candidate = token.strip().strip("'\"")
    if not candidate:
        return None

    if candidate.startswith("-") and not re.match(r"^[A-Za-z]:\\", candidate):
        return None

    if "=" in candidate:
        _, _, suffix = candidate.partition("=")
        if suffix.startswith("/") or re.match(r"^[A-Za-z]:\\", suffix):
            candidate = suffix

    if candidate.startswith("file://"):
        candidate = candidate[7:]

    if candidate.startswith("/"):
        return re.sub(r"/+", "/", candidate.rstrip("/")) or "/"

    if re.match(r"^[A-Za-z]:\\", candidate):
        return str(PureWindowsPath(candidate)).rstrip("\\")

    return None


def _matches_system_path(path_value: str) -> bool:
    """判断路径是否属于系统目录。"""
    for pattern in DANGEROUS_PATH_PATTERNS:
        if pattern.match(path_value):
            return True

    return any(_path_starts_with(path_value, system_dir) for system_dir in SYSTEM_DIRS)


def _path_starts_with(path_value: str, system_dir: str) -> bool:
    """判断路径是否位于给定系统目录之下。"""
    if path_value.startswith("/"):
        normalized_path = re.sub(r"/+", "/", path_value.rstrip("/")) or "/"
        normalized_dir = re.sub(r"/+", "/", system_dir.rstrip("/")) or "/"
        return normalized_path == normalized_dir or normalized_path.startswith(f"{normalized_dir}/")

    if re.match(r"^[A-Za-z]:\\", path_value):
        normalized_path = str(PureWindowsPath(path_value)).rstrip("\\").lower()
        normalized_dir = str(PureWindowsPath(system_dir)).rstrip("\\").lower()
        return normalized_path == normalized_dir or normalized_path.startswith(f"{normalized_dir}\\")

    return False


def get_dangerous_reason(command: list[str] | None) -> str | None:
    """返回危险原因。"""
    if not command:
        return None

    for pattern in DANGEROUS_PATTERNS:
        if matches_prefix(command, pattern):
            return f"危险命令模式: {' '.join(pattern)}"

    if contains_system_path(command):
        return "访问系统目录或敏感路径"

    if _is_fork_bomb(command):
        return "检测到 fork bomb 模式"

    return None


def get_command_risk_level(command: list[str] | None) -> str:
    """返回命令风险等级。"""
    if not command:
        return "low"

    if is_dangerous_command(command):
        return "high"

    cmd_lower = command[0].lower()
    write_commands = {"rm", "del", "rmdir", "mkdir", "mv", "cp", "chmod", "chown"}
    if cmd_lower in write_commands:
        return "medium"

    network_commands = {"curl", "wget", "ssh", "scp", "rsync"}
    if cmd_lower in network_commands:
        return "medium"

    read_commands = {"ls", "cat", "head", "tail", "grep", "find", "pwd", "whoami"}
    if cmd_lower in read_commands:
        return "low"

    return "low"
