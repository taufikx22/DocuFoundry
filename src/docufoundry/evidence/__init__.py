"""Evidence provenance, region geometry, citations, and data lineage."""

from docufoundry.evidence.citations import Citation, GroundedAnswer
from docufoundry.evidence.lineage import FieldLineage, build_lineage_records
from docufoundry.evidence.regions import (
    FieldEvidence,
    bbox_iou,
    verify_evidence_matches_text,
)

__all__ = [
    "Citation",
    "FieldEvidence",
    "FieldLineage",
    "GroundedAnswer",
    "bbox_iou",
    "build_lineage_records",
    "verify_evidence_matches_text",
]
