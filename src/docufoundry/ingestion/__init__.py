"""Document ingestion, checksums, metadata models, and exact deduplication."""

from docufoundry.ingestion.dedupe import find_exact_duplicate
from docufoundry.ingestion.metadata import (
    DocumentRecord,
    DocumentStatus,
    IngestionResult,
    PageRecord,
    ProcessingError,
    ProcessingRunRecord,
    compute_sha256,
)
from docufoundry.ingestion.uploader import ingest_document, ingest_path

__all__ = [
    "DocumentRecord",
    "DocumentStatus",
    "IngestionResult",
    "PageRecord",
    "ProcessingError",
    "ProcessingRunRecord",
    "compute_sha256",
    "find_exact_duplicate",
    "ingest_document",
    "ingest_path",
]
