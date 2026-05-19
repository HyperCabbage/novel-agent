"""配置加载与启动配置索引辅助函数。"""

from pathlib import Path
from typing import Any

import yaml

from .defaults import CONFIG_FILENAME, USER_CONFIG_DIR, USER_PROFILE_PATH
from .models import Config


def get_package_config_dir() -> Path:
    """返回包内默认配置目录。"""
    return Path(__file__).parent


def get_profile_config_path() -> Path | None:
    """读取 Sprite 启动配置索引中记录的当前配置路径。"""
    if not USER_PROFILE_PATH.exists():
        return None

    try:
        with open(USER_PROFILE_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return None

    active_config = data.get("active_config")
    if not active_config:
        return None

    return Path(active_config).expanduser()


def write_profile_config_path(config_path: str | Path) -> None:
    """保存当前 Sprite 配置路径，供后续命令行启动使用。"""
    USER_PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {"active_config": str(Path(config_path).expanduser().resolve())}
    with open(USER_PROFILE_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, sort_keys=False)


def find_config_file(filename: str) -> Path | None:
    """按 Sprite 的搜索顺序查找配置文件。"""
    if filename == CONFIG_FILENAME:
        profile_config = get_profile_config_path()
        if profile_config and profile_config.exists():
            return profile_config

    dev_config = Path.cwd() / "agent" / "config" / filename
    if dev_config.exists():
        return dev_config

    user_config = USER_CONFIG_DIR / filename
    if user_config.exists():
        return user_config

    package_config = get_package_config_dir() / filename
    if package_config.exists():
        return package_config

    return None


def get_default_config_path() -> Path:
    """返回 Sprite 默认会使用的配置路径。"""
    config_path = find_config_file(CONFIG_FILENAME)
    if config_path:
        return config_path
    return get_package_config_dir() / CONFIG_FILENAME


def load_config() -> Config:
    """从默认搜索路径加载配置。"""
    config_path = get_default_config_path()
    if not config_path.exists():
        raise FileNotFoundError("Configuration file not found. Run `sprite` to initialize Sprite.")
    return load_config_from_yaml(config_path)


def load_config_from_yaml(config_path: str | Path) -> Config:
    """从 YAML 文件加载配置对象。"""
    config_path = Path(config_path).expanduser()
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file does not exist: {config_path}")

    with open(config_path, encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not data:
        raise ValueError("Configuration file is empty")

    return parse_config(data)


def parse_config(data: dict[str, Any]) -> Config:
    """解析新的分组配置结构；不再兼容旧的平铺字段。"""
    allowed_top_level = {"home_dir", "llm", "agent", "tools", "paths", "policy", "tool_results"}
    unsupported = sorted(set(data) - allowed_top_level)
    if unsupported:
        raise ValueError(
            "Unsupported top-level config fields: "
            f"{', '.join(unsupported)}. Use grouped sections: llm, agent, tools, paths, policy, tool_results."
        )

    llm_data = data.get("llm")
    if not isinstance(llm_data, dict):
        raise ValueError("Configuration file missing required section: llm")

    if "api_key" not in llm_data:
        raise ValueError("Configuration file missing required field: api_key")

    if not llm_data["api_key"] or llm_data["api_key"] == "YOUR_API_KEY_HERE":
        raise ValueError("Please configure a valid API Key")

    # 构建 policy_config 容器

    policy_config_data = {"policy": {}, "tool_results": {}}
    if "policy" in data:
        policy_config_data["policy"] = data["policy"]
    if "tool_results" in data:
        policy_config_data["tool_results"] = data["tool_results"]

    return Config(
        llm=llm_data,
        agent=data.get("agent") or {},
        tools=data.get("tools") or {},
        paths=data.get("paths") or {},
        policy_config=policy_config_data,
        home_dir=data.get("home_dir"),
    )