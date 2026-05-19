"""
Session 模块 - 会话持久化与多会话管理

提供会话消息持久化、多会话索引管理功能。
支持会话恢复、会话切换、会话列表等操作。

主要组件：
- SessionMeta: 会话元数据模型
- SessionStore: 会话消息持久化存储
- SessionIndex: 会话索引管理
- SessionManager: 会话管理器

目录结构：
~/.sprite/sessions/
├── index.json          # 会话索引
└── {session_id}/
    ├── meta.json      # 会话元数据
    └── messages.json  # 消息历史
"""

from agent.session.index import SessionIndex
from agent.session.manager import SessionManager
from agent.session.models import SessionMeta
from agent.session.store import SessionStore

__all__ = [
    "SessionMeta",
    "SessionStore",
    "SessionIndex",
    "SessionManager",
]

__version__ = "1.0.0"