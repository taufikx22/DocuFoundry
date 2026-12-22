"""Human review decision application and audit trail recording."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from docufoundry.ingestion.metadata import DocumentStatus
from docufoundry.storage.metadata_store import MetadataStore


class ReviewDecisionRequest(BaseModel):
    action: Literal["approve", "correct", "reject"]
    reviewer: str = "reviewer"
    reason: str | None = None
    corrections: dict[str, Any] = Field(default_factory=dict)


def apply_review_decision(
    document_id: str,
    decision: ReviewDecisionRequest,
    metadata_store: MetadataStore,
) -> dict[str, Any]:
    """Apply a reviewer's approve/correct/reject decision and log feedback."""
    doc = metadata_store.get_document(document_id)
    if doc is None:
        raise KeyError(f"Document not found: {document_id}")

    latest = metadata_store.get_latest_result(document_id)
    original_fields = latest["fields"] if latest else {}
    pipeline_version = latest["pipeline_version"] if latest else "unknown"

    if decision.action in {"approve", "correct"}:
        new_status = DocumentStatus.APPROVED
        task_status = "RESOLVED"
    else:
        new_status = DocumentStatus.FAILED
        task_status = "REJECTED"

    metadata_store.apply_review_corrections(
        document_id=document_id,
        corrections=decision.corrections if decision.action == "correct" else {},
        new_status=new_status,
    )
    metadata_store.resolve_review_task(document_id, status=task_status)
    metadata_store.record_review_decision(
        document_id=document_id,
        action=decision.action,
        reviewer=decision.reviewer,
        pipeline_version=pipeline_version,
        original_fields=original_fields,
        corrections=decision.corrections,
        reason=decision.reason,
    )
    return {
        "document_id": document_id,
        "action": decision.action,
        "status": new_status.value,
        "task_status": task_status,
        "applied_corrections": decision.corrections if decision.action == "correct" else {},
    }
