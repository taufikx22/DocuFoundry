"""API request and response Pydantic contracts (Section 45)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class UploadResponse(BaseModel):
    document_id: str
    filename: str
    status: str
    is_duplicate: bool = False
    job_id: int | None = None


class BatchUploadItem(BaseModel):
    path: str


class BatchUploadRequest(BaseModel):
    paths: list[str] = Field(min_length=1)


class AskRequest(BaseModel):
    question: str = Field(min_length=2)


class StatusResponse(BaseModel):
    document_id: str
    status: str
    page_count: int
    error: dict[str, Any] | None = None
    updated_at: str
