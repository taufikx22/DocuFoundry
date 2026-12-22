"""End-to-end field data lineage representation (Section 47)."""

from __future__ import annotations

from pydantic import BaseModel

from docufoundry.evidence.regions import FieldEvidence


class FieldLineage(BaseModel):
    """Traces a single extracted field back to source document SHA-256."""

    field: str
    value: str
    document_id: str
    source_sha256: str
    pipeline_version: str
    extraction_id: int | None = None
    backend_name: str
    page: int
    bbox: tuple[float, float, float, float]
    source_method: str
    confidence: float


def build_lineage_records(
    document_id: str,
    source_sha256: str,
    pipeline_version: str,
    backend_name: str,
    evidence: list[FieldEvidence],
    extraction_id: int | None = None,
) -> list[FieldLineage]:
    return [
        FieldLineage(
            field=ev.field,
            value=ev.value,
            document_id=document_id,
            source_sha256=source_sha256,
            pipeline_version=pipeline_version,
            extraction_id=extraction_id,
            backend_name=backend_name,
            page=ev.page,
            bbox=ev.bbox,
            source_method=ev.source_method,
            confidence=ev.confidence,
        )
        for ev in evidence
    ]
