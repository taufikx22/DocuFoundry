"""Document ingestion service: validate -> checksum -> dedupe -> store -> record."""

from __future__ import annotations

import mimetypes
import uuid
from pathlib import Path
from typing import Any

import pymupdf

from docufoundry.config import IngestionConfig
from docufoundry.ingestion.dedupe import find_exact_duplicate
from docufoundry.ingestion.metadata import (
    DocumentRecord,
    DocumentStatus,
    IngestionResult,
    compute_sha256,
)
from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import ObjectStore

SUPPORTED_SUFFIX_MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class IngestionError(ValueError):
    """Non-retryable ingestion error raised for invalid or unsupported inputs."""

    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category
        self.retryable = False


def _detect_content_type(file_path: Path, data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"

    suffix_mime = SUPPORTED_SUFFIX_MIME.get(file_path.suffix.lower())
    if suffix_mime:
        return suffix_mime

    guessed, _ = mimetypes.guess_type(file_path.name)
    return guessed or "application/octet-stream"


def _inspect_page_count(data: bytes, content_type: str) -> int:
    if content_type == "application/pdf":
        try:
            with pymupdf.open(stream=data, filetype="pdf") as pdf:
                return pdf.page_count
        except Exception as exc:
            raise IngestionError("CORRUPT_PDF", f"Failed to open PDF: {exc}") from exc
    if content_type in {"image/png", "image/jpeg"}:
        return 1
    return 0


def ingest_document(
    file_path: str | Path,
    object_store: ObjectStore,
    metadata_store: MetadataStore,
    config: IngestionConfig | None = None,
    source_id: str | None = None,
    source_metadata: dict[str, Any] | None = None,
) -> IngestionResult:
    """Ingest a single file into object storage and the metadata store.

    Exact duplicates (identical SHA-256) return the existing DocumentRecord with
    ``is_duplicate=True`` without overwriting stored artifacts.
    """
    cfg = config or IngestionConfig()
    path = Path(file_path)
    if not path.is_file():
        raise IngestionError("FILE_NOT_FOUND", f"File does not exist: {path}")

    data = path.read_bytes()
    size_bytes = len(data)
    if size_bytes == 0:
        raise IngestionError("EMPTY_FILE", f"File is empty: {path}")

    max_bytes = cfg.max_file_size_mb * 1024 * 1024
    if size_bytes > max_bytes:
        raise IngestionError(
            "FILE_TOO_LARGE",
            f"File size {size_bytes} exceeds limit of {cfg.max_file_size_mb} MB",
        )

    content_type = _detect_content_type(path, data)
    if content_type not in cfg.allowed_content_types:
        raise IngestionError(
            "UNSUPPORTED_DOCUMENT",
            f"Unsupported content type {content_type!r} for {path.name}",
        )

    sha256 = compute_sha256(data)
    existing = find_exact_duplicate(metadata_store, sha256)
    if existing is not None:
        return IngestionResult(document=existing, is_duplicate=True)

    page_count = _inspect_page_count(data, content_type)
    document_id = f"doc_{uuid.uuid4().hex[:12]}"
    ext = path.suffix.lower() or (".pdf" if content_type == "application/pdf" else "")
    object_key = f"raw/{document_id}/original{ext}"

    storage_uri = object_store.put_bytes(object_key, data, content_type=content_type)

    record = DocumentRecord(
        document_id=document_id,
        sha256=sha256,
        filename=path.name,
        content_type=content_type,
        size_bytes=size_bytes,
        page_count=page_count,
        object_key=object_key,
        storage_uri=storage_uri,
        source_id=source_id,
        status=DocumentStatus.RECEIVED,
        source_metadata=source_metadata or {},
    )
    metadata_store.insert_document(record)
    metadata_store.record_artifact(
        document_id=document_id,
        artifact_type="raw_document",
        pipeline_version="raw",
        object_key=object_key,
        storage_uri=storage_uri,
    )
    return IngestionResult(document=record, is_duplicate=False)


def ingest_path(
    target: str | Path,
    object_store: ObjectStore,
    metadata_store: MetadataStore,
    config: IngestionConfig | None = None,
) -> list[IngestionResult]:
    """Ingest a single file or all supported files in a directory (sorted by name)."""
    path = Path(target)
    if path.is_file():
        return [ingest_document(path, object_store, metadata_store, config=config)]
    if not path.is_dir():
        raise IngestionError("PATH_NOT_FOUND", f"Path does not exist: {path}")

    results: list[IngestionResult] = []
    for file_path in sorted(path.iterdir()):
        if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_SUFFIX_MIME:
            results.append(
                ingest_document(file_path, object_store, metadata_store, config=config)
            )
    return results
