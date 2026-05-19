"""记忆数据模型。"""

from datetime import datetime
from uuid import uuid4

from pydantic import BaseModel, Field


class MemoryNote(BaseModel):
    """一条持久化记忆记录。"""

    id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=datetime.now)
    category: str = "general"
    content: str
