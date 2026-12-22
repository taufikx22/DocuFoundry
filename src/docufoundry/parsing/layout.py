"""Layout persistence and human-readable inspection helpers."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from docufoundry.ingestion.metadata import (
    DocumentStatus,
    PageRecord,
    ProcessingError,
    ProcessingRunRecord,
)
from docufoundry.parsing.base import DocumentParser, ParsedDocument

if TYPE_CHECKING:
    from docufoundry.storage.metadata_store import MetadataStore
    from docufoundry.storage.object_store import ObjectStore


def parse_and_store(
    document_id: str,
    parser: DocumentParser,
    object_store: ObjectStore,
    metadata_store: MetadataStore,
    pipeline_version: str = "0.1.0",
) -> ParsedDocument:
    """Fetch a stored document, parse it, persist layout JSON, and record lineage."""
    doc = metadata_store.get_document(document_id)
    if doc is None:
        raise KeyError(f"Document not found: {document_id}")

    if doc.content_type != "application/pdf":
        err = ProcessingError(
            category="UNSUPPORTED_DOCUMENT",
            retryable=False,
            message=f"Parser {parser.name!r} supports application/pdf only, got {doc.content_type!r}",
        )
        metadata_store.update_status(document_id, DocumentStatus.FAILED, error=err)
        metadata_store.record_processing_run(
            ProcessingRunRecord(
                document_id=document_id,
                pipeline_version=pipeline_version,
                stage="parse",
                parser_name=parser.name,
                status=DocumentStatus.FAILED,
                duration_ms=0,
                error=err,
            )
        )
        raise ValueError(err.message)

    start = time.perf_counter()
    try:
        raw_bytes = object_store.get_bytes(doc.object_key)
        parsed = parser.parse_bytes(document_id=document_id, data=raw_bytes)
        layout_json = parsed.model_dump_json(indent=2).encode("utf-8")
        artifact_key = f"parsed/{document_id}/{pipeline_version}/{parser.name}_layout.json"
        storage_uri = object_store.put_bytes(
            artifact_key, layout_json, content_type="application/json"
        )
        duration_ms = int((time.perf_counter() - start) * 1000)

        metadata_store.replace_pages(
            document_id,
            [
                PageRecord(
                    page_number=p.page_number,
                    width_pt=p.width_pt,
                    height_pt=p.height_pt,
                    char_count=p.char_count,
                    is_likely_scanned=p.is_likely_scanned,
                )
                for p in parsed.pages
            ],
        )
        metadata_store.record_artifact(
            document_id=document_id,
            artifact_type=f"layout_{parser.name}",
            pipeline_version=pipeline_version,
            object_key=artifact_key,
            storage_uri=storage_uri,
        )
        metadata_store.update_status(
            document_id, DocumentStatus.PARSED, error=None, page_count=parsed.page_count
        )
        metadata_store.record_processing_run(
            ProcessingRunRecord(
                document_id=document_id,
                pipeline_version=pipeline_version,
                stage="parse",
                parser_name=parser.name,
                status=DocumentStatus.PARSED,
                duration_ms=duration_ms,
                artifact_key=artifact_key,
            )
        )
        return parsed
    except Exception as exc:
        duration_ms = int((time.perf_counter() - start) * 1000)
        err = ProcessingError(
            category="LAYOUT_ERROR",
            retryable=False,
            message=str(exc),
        )
        metadata_store.update_status(document_id, DocumentStatus.FAILED, error=err)
        metadata_store.record_processing_run(
            ProcessingRunRecord(
                document_id=document_id,
                pipeline_version=pipeline_version,
                stage="parse",
                parser_name=parser.name,
                status=DocumentStatus.FAILED,
                duration_ms=duration_ms,
                error=err,
            )
        )
        raise


def format_parsed_document(parsed: ParsedDocument) -> str:
    """Format extracted text blocks and normalized bboxes for CLI inspection."""
    lines = [
        f"Document: {parsed.document_id} | Parser: {parsed.parser_name} | Pages: {parsed.page_count}"
    ]
    for page in parsed.pages:
        scanned_flag = " [LIKELY_SCANNED]" if page.is_likely_scanned else ""
        lines.append(
            f"\n--- Page {page.page_number} ({page.width_pt:.0f}x{page.height_pt:.0f}pt, "
            f"{page.char_count} chars, {len(page.blocks)} blocks){scanned_flag} ---"
        )
        for block in page.blocks:
            x0, y0, x1, y1 = block.bbox
            preview = " / ".join(line.strip() for line in block.text.splitlines() if line.strip())
            lines.append(f"  [{x0:.3f}, {y0:.3f}, {x1:.3f}, {y1:.3f}]  {preview}")
    return "\n".join(lines)
