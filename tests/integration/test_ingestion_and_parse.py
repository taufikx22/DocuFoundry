"""Integration tests for M1 ingestion/dedupe and M2 PyMuPDF parsing."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest

from docufoundry.ingestion.metadata import DocumentStatus, compute_sha256
from docufoundry.ingestion.uploader import IngestionError, ingest_document
from docufoundry.parsing.layout import format_parsed_document, parse_and_store
from docufoundry.parsing.pdf_parser import PyMuPDFParser
from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import LocalObjectStore


def _make_sample_pdf(path: Path, lines: list[str], blank_page: bool = False) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    if not blank_page:
        y = 72
        for line in lines:
            page.insert_text((72, y), line, fontsize=11)
            y += 18
    pdf_bytes = doc.tobytes()
    doc.close()
    path.write_bytes(pdf_bytes)
    return pdf_bytes


def test_ingest_dedupe_and_parse_end_to_end(tmp_path: Path) -> None:
    pdf_path = tmp_path / "inv.pdf"
    dup_path = tmp_path / "inv_copy.pdf"
    raw_bytes = _make_sample_pdf(
        pdf_path,
        [
            "INVOICE",
            "Invoice No.: INV-3921",
            "Vendor: Example Systems Ltd",
            "Subtotal: USD 1000.00",
            "Tax: USD 80.00",
            "Total: USD 1080.00",
        ],
    )
    dup_path.write_bytes(raw_bytes)

    object_store = LocalObjectStore(tmp_path / "objects")
    metadata_store = MetadataStore(tmp_path / "meta.db")

    # 1. First ingestion stores artifact & metadata
    first = ingest_document(pdf_path, object_store, metadata_store)
    assert first.is_duplicate is False
    assert first.document.status == DocumentStatus.RECEIVED
    assert first.document.sha256 == compute_sha256(raw_bytes)
    assert first.document.page_count == 1
    assert object_store.get_bytes(first.document.object_key) == raw_bytes

    # 2. Exact duplicate returns existing document_id without duplicating rows
    second = ingest_document(dup_path, object_store, metadata_store)
    assert second.is_duplicate is True
    assert second.document.document_id == first.document.document_id
    assert len(metadata_store.list_documents()) == 1

    # 3. Parse and persist layout artifact with normalized bounding boxes
    parser = PyMuPDFParser(min_chars_for_digital_page=40)
    parsed = parse_and_store(
        first.document.document_id,
        parser=parser,
        object_store=object_store,
        metadata_store=metadata_store,
        pipeline_version="0.1.0",
    )
    assert parsed.page_count == 1
    assert parsed.pages[0].is_likely_scanned is False
    assert "INV-3921" in parsed.full_text
    assert "1080.00" in parsed.full_text
    assert len(parsed.pages[0].blocks) > 0
    for block in parsed.pages[0].blocks:
        x0, y0, x1, y1 = block.bbox
        assert 0.0 <= x0 <= x1 <= 1.0
        assert 0.0 <= y0 <= y1 <= 1.0

    # 4. Status, pages, artifacts, and idempotent processing run are persisted
    updated = metadata_store.get_document(first.document.document_id)
    assert updated is not None
    assert updated.status == DocumentStatus.PARSED
    assert len(metadata_store.get_pages(first.document.document_id)) == 1

    artifacts = {a["artifact_type"]: a for a in metadata_store.get_artifacts(first.document.document_id)}
    assert "raw_document" in artifacts
    assert "layout_pymupdf" in artifacts
    stored_layout = json.loads(object_store.get_bytes(artifacts["layout_pymupdf"]["object_key"]))
    assert stored_layout["document_id"] == first.document.document_id

    # Re-parsing the same (document_id, pipeline_version, stage) updates idempotently
    parse_and_store(
        first.document.document_id,
        parser=parser,
        object_store=object_store,
        metadata_store=metadata_store,
        pipeline_version="0.1.0",
    )
    assert len(metadata_store.get_processing_runs(first.document.document_id)) == 1

    rendered = format_parsed_document(parsed)
    assert "INV-3921" in rendered


def test_blank_pdf_flagged_as_likely_scanned(tmp_path: Path) -> None:
    pdf_path = tmp_path / "blank.pdf"
    _make_sample_pdf(pdf_path, [], blank_page=True)

    object_store = LocalObjectStore(tmp_path / "objects")
    metadata_store = MetadataStore(tmp_path / "meta.db")

    res = ingest_document(pdf_path, object_store, metadata_store)
    parsed = parse_and_store(
        res.document.document_id,
        parser=PyMuPDFParser(min_chars_for_digital_page=40),
        object_store=object_store,
        metadata_store=metadata_store,
    )
    assert parsed.pages[0].char_count == 0
    assert parsed.pages[0].is_likely_scanned is True


def test_rejects_corrupt_and_unsupported_files(tmp_path: Path) -> None:
    object_store = LocalObjectStore(tmp_path / "objects")
    metadata_store = MetadataStore(tmp_path / "meta.db")

    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\nnot really a valid pdf body")
    with pytest.raises(IngestionError) as exc_info:
        ingest_document(bad_pdf, object_store, metadata_store)
    assert exc_info.value.category == "CORRUPT_PDF"

    unsupported = tmp_path / "notes.txt"
    unsupported.write_text("hello", encoding="utf-8")
    with pytest.raises(IngestionError) as exc_info:
        ingest_document(unsupported, object_store, metadata_store)
    assert exc_info.value.category == "UNSUPPORTED_DOCUMENT"
