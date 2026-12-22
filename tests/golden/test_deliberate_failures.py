"""Golden suite covering all 7 deliberate failure exercises from Section 40."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf

from docufoundry.classification.base import DocumentType
from docufoundry.config import AppConfig, MetadataConfig, StorageConfig, WorkerConfig
from docufoundry.evidence.regions import FieldEvidence
from docufoundry.extraction.base import ExtractionOutput, ProviderBackendError
from docufoundry.extraction.providers import LayoutRulesExtractor, SimpleTextExtractor
from docufoundry.ingestion.metadata import DocumentStatus
from docufoundry.ingestion.uploader import ingest_document
from docufoundry.orchestration.jobs import process_document
from docufoundry.parsing.base import ParsedDocument
from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import LocalObjectStore
from docufoundry.validation.fields import validate_fields


def _make_cfg(tmp_path: Path) -> tuple[AppConfig, LocalObjectStore, MetadataStore]:
    cfg = AppConfig(
        storage=StorageConfig(backend="local", local_dir=tmp_path / "obj"),
        metadata=MetadataConfig(db_path=tmp_path / "meta.db"),
        worker=WorkerConfig(max_attempts=3, base_backoff_seconds=0.01),
    )
    return cfg, LocalObjectStore(cfg.storage.local_dir), MetadataStore(cfg.metadata.db_path)


def _write_pdf(path: Path, lines: list[str]) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    y = 60
    for line in lines:
        page.insert_text((60, y), line, fontsize=10)
        y += 18
    path.write_bytes(doc.tobytes())
    doc.close()
    return path


def test_ex1_ocr_degradation_routes_to_review(tmp_path: Path) -> None:
    """Exercise 1: Blank/low-text scan drops quality and routes to REVIEW_REQUIRED."""
    cfg, obj, meta = _make_cfg(tmp_path)
    pdf = _write_pdf(tmp_path / "empty_scan.pdf", [])
    ing = ingest_document(pdf, obj, meta)
    out = process_document(ing.document.document_id, obj, meta, cfg)
    assert out.status == DocumentStatus.REVIEW_REQUIRED
    assert "OCR_REQUIRED_OR_POOR_SCAN" in out.review_reasons


def test_ex2_baseline_simple_text_degrades_vs_layout_rules(tmp_path: Path) -> None:
    """Exercise 2: Plain-text baseline misses vendor & line items compared to layout extractor."""
    sample = Path("data/samples/invoice_001.pdf")
    cfg, obj, meta = _make_cfg(tmp_path)
    ing = ingest_document(sample, obj, meta)
    layout_out = process_document(
        ing.document.document_id, obj, meta, cfg, extractor_override=LayoutRulesExtractor()
    )
    simple_out = process_document(
        ing.document.document_id, obj, meta, cfg, extractor_override=SimpleTextExtractor()
    )
    assert layout_out.fields["vendor_name"] is not None
    assert len(layout_out.line_items) > 0
    assert simple_out.fields["vendor_name"] is None
    assert len(simple_out.line_items) == 0


def test_ex3_arithmetic_contradiction_caught_on_invoice_023(tmp_path: Path) -> None:
    """Exercise 3: Deliberate arithmetic mismatch fixture MUST fail tax_math & enter review."""
    sample = Path("data/samples/invoice_023.pdf")
    cfg, obj, meta = _make_cfg(tmp_path)
    ing = ingest_document(sample, obj, meta)
    out = process_document(ing.document.document_id, obj, meta, cfg)
    assert out.status == DocumentStatus.REVIEW_REQUIRED
    assert any(vr.rule_name == "tax_math" and vr.status == "FAIL" for vr in out.validation_results)
    assert out.confidence.final_score <= 0.59


def test_ex4_transient_provider_timeout_retries_and_succeeds(tmp_path: Path) -> None:
    """Exercise 4: Flaky backend times out twice, succeeds on attempt 3 via bounded retry."""

    class FlakyBackend:
        name = "flaky_vlm"
        cost_per_page_usd = 0.01

        def __init__(self) -> None:
            self.calls = 0

        def extract(
            self,
            document_id: str,
            document_type: DocumentType,
            parsed: ParsedDocument,
            page_images: list[bytes] | None = None,
        ) -> ExtractionOutput:
            self.calls += 1
            if self.calls < 3:
                raise ProviderBackendError("MODEL_TIMEOUT", "Simulated provider timeout", retryable=True)
            return LayoutRulesExtractor().extract(document_id, document_type, parsed, page_images)

    sample = Path("data/samples/invoice_001.pdf")
    cfg, obj, meta = _make_cfg(tmp_path)
    ing = ingest_document(sample, obj, meta)
    flaky = FlakyBackend()
    out = process_document(ing.document.document_id, obj, meta, cfg, extractor_override=flaky)
    assert out.attempts == 3
    assert flaky.calls == 3
    assert out.status == DocumentStatus.APPROVED


def test_ex5_duplicate_upload_prevented(tmp_path: Path) -> None:
    """Exercise 5: Exact duplicate invoice_025 matches invoice_001 SHA-256."""
    cfg, obj, meta = _make_cfg(tmp_path)
    first = ingest_document(Path("data/samples/invoice_001.pdf"), obj, meta)
    second = ingest_document(Path("data/samples/invoice_025.pdf"), obj, meta)
    assert first.is_duplicate is False
    assert second.is_duplicate is True
    assert first.document.document_id == second.document.document_id
    assert len(meta.list_documents()) == 1


def test_ex6_degraded_model_regression_detected(tmp_path: Path) -> None:
    """Exercise 6: A deliberately degraded extractor causes review routing & low score."""

    class DegradedExtractor:
        name = "degraded_v0"
        cost_per_page_usd = 0.0

        def extract(
            self,
            document_id: str,
            document_type: DocumentType,
            parsed: ParsedDocument,
            page_images: list[bytes] | None = None,
        ) -> ExtractionOutput:
            return ExtractionOutput(
                document_type=document_type,
                backend_name=self.name,
                fields={"invoice_number": "WRONG"},
                model_confidence=0.2,
            )

    cfg, obj, meta = _make_cfg(tmp_path)
    ing = ingest_document(Path("data/samples/invoice_001.pdf"), obj, meta)
    out = process_document(ing.document.document_id, obj, meta, cfg, extractor_override=DegradedExtractor())
    assert out.status == DocumentStatus.REVIEW_REQUIRED
    assert out.confidence.final_score < 0.6


def test_ex7_evidence_mismatch_flagged(tmp_path: Path) -> None:
    """Exercise 7: Correct value with wrong bounding-box region triggers evidence_mismatch."""
    from docufoundry.parsing.pdf_parser import PyMuPDFParser

    raw = Path("data/samples/invoice_001.pdf").read_bytes()
    parsed = PyMuPDFParser().parse_bytes("doc_1", raw)
    fields: dict[str, Any] = {
        "invoice_number": "INV-2026-1001",
        "invoice_date": "2026-08-21",
        "vendor_name": "Northwind Components Ltd",
        "currency": "USD",
        "subtotal": "2700.57",
        "tax": "216.05",
        "total": "2916.62",
    }
    wrong_evidence = [
        FieldEvidence(
            field="total",
            value="2916.62",
            page=1,
            bbox=(0.0, 0.0, 0.05, 0.05),  # Top-left corner does NOT contain total
            source_method="test",
            confidence=0.95,
        )
    ]
    results = validate_fields(DocumentType.INVOICE, fields, evidence=wrong_evidence, parsed=parsed)
    assert any(r.rule_name == "evidence_mismatch" and r.field_name == "total" and r.status == "FAIL" for r in results)
