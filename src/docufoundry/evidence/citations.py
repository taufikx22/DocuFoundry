"""Grounded citation models for document Q&A (Section 29)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Citation(BaseModel):
    document_id: str
    field: str | None = None
    page: int = Field(ge=1)
    bbox: tuple[float, float, float, float]
    snippet: str


class GroundedAnswer(BaseModel):
    question: str
    answer: str | None = None
    grounded: bool
    confidence: float = Field(ge=0.0, le=1.0)
    citations: list[Citation] = Field(default_factory=list)
    reason: str | None = None
