from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Character(BaseModel):
    id: str
    name: str
    role: Literal["protagonist", "supporting", "antagonist", "minor"] = "supporting"
    description: str = ""
    backstory: str = ""
    traits: list[str] = Field(default_factory=list)
    relationships: dict[str, str] = Field(default_factory=dict)
    motivations: list[str] = Field(default_factory=list)
    arc_progression: dict[str, str] = Field(default_factory=dict)
    character_sheet_path: str | None = None
    character_sheet: str = ""
