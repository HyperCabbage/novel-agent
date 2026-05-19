from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ChapterPlan(BaseModel):
    chapter_number: int
    title: str = ""
    synopsis: str = ""
    key_points: list[str] = Field(default_factory=list)
    arc_id: str = ""


class Arc(BaseModel):
    id: str
    name: str
    description: str = ""
    status: Literal["planned", "active", "pending", "in_progress", "completed"] = "planned"
    chapter_ids: list[str] = Field(default_factory=list)
    major_events: list[str] = Field(default_factory=list)


class Act(BaseModel):
    name: str
    chapters_planned: int = 0
    chapters_written: int = 0
    synopsis: str = ""
    arcs: list[Arc] = Field(default_factory=list)
    chapter_plans: list[ChapterPlan] = Field(default_factory=list)


class StoryOutline(BaseModel):
    acts: list[Act] = Field(default_factory=list)
    current_arc_id: str | None = None
    genre: str = ""
    premise: str = ""
    ending_goal: str = ""
    total_chapters: int = 0
