"""Provider-agnostic extractor Protocol and output contract (Section 24)."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, Field

from docufoundry.classification.base import DocumentType
from docufoundry.evidence.regions import FieldEvidence


class ProviderBackendError(RuntimeError):
    """Structured extraction backend error with explicit retryability (Section 22)."""

    def __init__(self, category: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.category = category
        self.retryable = retryable


class ExtractionOutput(BaseModel):
    document_type: DocumentType
    backend_name: str
    fields: dict[str, Any] = Field(default_factory=dict)
    line_items: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[FieldEvidence] = Field(default_factory=list)
    model_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    tokens_used: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)


class ExtractorBackend(Protocol):
    """Common interface allowing backends to be swapped or benchmarked via config."""

    name: str
    cost_per_page_usd: float

    def extract(
        self,
        document_id: str,
        document_type: DocumentType,
        parsed: Any,
        page_images: list[bytes] | None = None,
    ) -> ExtractionOutput:
        ...
