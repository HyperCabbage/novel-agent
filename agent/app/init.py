"""Sprite 应用初始化逻辑。"""

from __future__ import annotations

from pathlib import Path

import yaml

from agent.config.defaults import DEFAULT_SPRITE_HOME
from agent.config.loader import get_package_config_dir, write_profile_config_path
from agent.config.provider_presets import (
    PROVIDER_PRESETS,
    ProviderPreset,
    get_provider_preset,
)


def normalize_sprite_home(home_dir: str | Path | None = None) -> Path:
    """规范化 Sprite 主目录，末级目录未指定 .sprite 时自动补齐。"""
    path = Path(home_dir or DEFAULT_SPRITE_HOME).expanduser()
    if path.name != ".sprite":
        path = path / ".sprite"
    return path


def provider_presets() -> list[ProviderPreset]:
    """返回初始化界面可展示的内置提供商预设。"""
    return list(PROVIDER_PRESETS.values())


def initialize_sprite_home(
    *,
    home_dir: str | Path | None,
    preset: ProviderPreset | str,
    model: str,
    api_key: str,
) -> Path:
    """创建 Sprite 主目录树，写入配置文件并更新配置索引。"""
    if isinstance(preset, str):
        preset = get_provider_preset(preset)

    resolved_home = normalize_sprite_home(home_dir).resolve()
    config_dir = resolved_home / "config"
    workspace_dir = resolved_home / "workspace"
    memory_dir = resolved_home / "memory"
    logs_dir = resolved_home / "logs"
    history_dir = resolved_home / "history"
    skills_dir = resolved_home / "skills"

    for directory in [config_dir, workspace_dir, memory_dir, logs_dir, history_dir, skills_dir]:
        directory.mkdir(parents=True, exist_ok=True)

    system_prompt_path = config_dir / "system_prompt.md"
    if not system_prompt_path.exists():
        bundled_prompt = get_package_config_dir() / "system_prompt.md"
        system_prompt_path.write_text(bundled_prompt.read_text(encoding="utf-8"), encoding="utf-8")

    config_path = config_dir / "config.yaml"
    payload = {
        "home_dir": str(resolved_home),
        "llm": {
            "api_key": api_key,
            "api_base": preset.api_base,
            "model": model,
            "provider": preset.provider,
            "max_tokens": 16384,
            "context_window_tokens": None,
            "retry": {
                "enabled": True,
                "max_retries": 3,
                "initial_delay": 1.0,
                "max_delay": 60.0,
                "exponential_base": 2.0,
            },
        },
        "agent": {
            "max_steps": 100,
            "workspace_dir": str(workspace_dir),
            "system_prompt_path": str(system_prompt_path),
        },
        "paths": {
            "memory_file": str(memory_dir / "memories.json"),
            "log_dir": str(logs_dir),
            "history_file": str(history_dir / "chat_history"),
        },
        "tools": {
            "grouped": {
                "filesystem": {
                    "enabled": True,
                    "allow_outside_workspace": False,
                },
                "shell": {
                    "enabled": True,
                },
                "memory": {
                    "enabled": True,
                },
                "skills": {
                    "enabled": True,
                },
            },
        },
    }
    with open(config_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, sort_keys=False, allow_unicode=True)

    write_profile_config_path(config_path)
    return config_path
