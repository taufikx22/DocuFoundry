"""Core document identity, status, error, and lineage models."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class DocumentStatus(StrEnum):
    RECEIVED = "RECEIVED"
    PREPROCESSING = "PREPROCESSING"
    CLASSIFIED = "CLASSIFIED"
    PARSED = "PARSED"
    EXTRACTED = "EXTRACTED"
    VALIDATING = "VALIDATING"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    APPROVED = "APPROVED"
    FAILED = "FAILED"


class ProcessingError(BaseModel):
    """Structured error record with explicit retryability (Section 22)."""

    category: str
    retryable: bool
    message: str


class PageRecord(BaseModel):
    page_number: int = Field(ge=1)
    width_pt: float = Field(gt=0)
    height_pt: float = Field(gt=0)
    char_count: int = Field(ge=0)
    is_likely_scanned: bool = False


class DocumentRecord(BaseModel):
    document_id: str
    sha256: str
    filename: str
    content_type: str
    size_bytes: int = Field(ge=0)
    page_count: int = Field(ge=0)
    object_key: str
    storage_uri: str
    source_id: str | None = None
    status: DocumentStatus = DocumentStatus.RECEIVED
    error: ProcessingError | None = None
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProcessingRunRecord(BaseModel):
    document_id: str
    pipeline_version: str
    stage: str
    parser_name: str | None = None
    status: DocumentStatus
    duration_ms: int = Field(ge=0)
    artifact_key: str | None = None
    error: ProcessingError | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class IngestionResult(BaseModel):
    document: DocumentRecord
    is_duplicate: bool = False


def compute_sha256(data: bytes) -> str:
    """Return the lowercase hex SHA-256 digest for raw document bytes."""
    return hashlib.sha256(data).hexdigest()
