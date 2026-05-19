from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Chapter(BaseModel):
    id: str = Field(default="", alias="id")
    title: str
    content: str = ""
    word_count: int = 0
    status: Literal["draft", "revised", "final"] = "draft"
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    plot_points: list[str] = Field(default_factory=list)
    arc_id: str | None = None
    chapter_number: int = 1

    model_config = {"populate_by_name": True}

    @classmethod
    def from_dict(cls, data: dict) -> Chapter:
        # 兼容旧格式：chapter_id → id
        if "chapter_id" in data and "id" not in data:
            data = {**data, "id": data.pop("chapter_id")}
        if "id" not in data:
            import uuid
            data["id"] = str(uuid.uuid4())
        return cls(**data)
