from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class DimensionScores(BaseModel):
    plot_coherence: int = 0
    character_consistency: int = 0
    prose_quality: int = 0
    core_theme: int = 0
    completeness: int = 0


class ChapterScore(BaseModel):
    chapter_id: str
    chapter_number: int
    title: str
    total_score: int = 0
    dimensions: DimensionScores = Field(default_factory=DimensionScores)
    summary: str = ""
    issues: list[str] = Field(default_factory=list)
    verdict: str = "FAIL"
    attempt: int = 1
    scored_at: str = ""


class ChapterExemplar(BaseModel):
    chapter_id: str
    chapter_number: int
    title: str
    score: int = 0
    dimensions: DimensionScores = Field(default_factory=DimensionScores)
    summary: str = ""
    best_paragraph: str = ""
    writing_techniques: list[str] = Field(default_factory=list)
    stored_at: str = ""


class QualityMemoryStore(BaseModel):
    exemplars: list[ChapterExemplar] = Field(default_factory=list)
    average_score: float = 0.0
    best_chapter_id: str = ""
    best_score: int = 0
    total_evaluations: int = 0
    score_trend: list[dict] = Field(default_factory=list)

    def add_exemplar(self, exemplar: ChapterExemplar) -> None:
        existing_ids = {e.chapter_id for e in self.exemplars}
        if exemplar.chapter_id in existing_ids:
            for i, e in enumerate(self.exemplars):
                if e.chapter_id == exemplar.chapter_id:
                    self.exemplars[i] = exemplar
                    break
        else:
            self.exemplars.append(exemplar)
        self._recalc_stats()

    def _recalc_stats(self) -> None:
        if not self.exemplars:
            self.average_score = 0.0
            self.best_chapter_id = ""
            self.best_score = 0
            return
        scores = [e.score for e in self.exemplars]
        self.average_score = sum(scores) / len(scores)
        best = max(self.exemplars, key=lambda e: e.score)
        self.best_score = best.score
        self.best_chapter_id = best.chapter_id
        self.total_evaluations = len(self.exemplars)
