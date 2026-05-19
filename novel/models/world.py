from __future__ import annotations

from pydantic import BaseModel, Field


class WorldSetting(BaseModel):
    id: str
    category: str
    name: str
    content: str = ""
    related_characters: list[str] = Field(default_factory=list)
    related_locations: list[str] = Field(default_factory=list)
    first_introduced_in: str | None = None
