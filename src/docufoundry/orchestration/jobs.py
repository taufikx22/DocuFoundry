"""End-to-end routed document pipeline and durable SQLite job worker (Sections 8, 21, 35)."""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field

from docufoundry.classification.base import ClassificationResult
from docufoundry.classification.classifier import classify_document
from docufoundry.config import AppConfig
from docufoundry.extraction.base import ExtractorBackend, ProviderBackendError
from docufoundry.extraction.providers import build_extractor
from docufoundry.ingestion.metadata import DocumentStatus, ProcessingError, ProcessingRunRecord
from docufoundry.observability.logging import get_logger
from docufoundry.observability.metrics import METRICS
from docufoundry.observability.tracing import PipelineTracer
from docufoundry.orchestration.retry import call_with_retry
from docufoundry.parsing.base import ParsedDocument
from docufoundry.parsing.layout import parse_and_store
from docufoundry.parsing.ocr import TesseractOCRParser
from docufoundry.parsing.pdf_parser import PyMuPDFParser
from docufoundry.preprocessing.images import estimate_ocr_quality
from docufoundry.preprocessing.pdf import render_pdf_pages
from docufoundry.review.queue import evaluate_review_triggers
from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import ObjectStore
from docufoundry.validation.arithmetic import validate_arithmetic
from docufoundry.validation.confidence import ConfidenceBreakdown, compute_confidence
from docufoundry.validation.fields import REQUIRED_BY_TYPE, ValidationResult, validate_fields
from docufoundry.validation.schema import validate_schema

_LOGGER = get_logger("docufoundry.pipeline")


class PipelineOutcome(BaseModel):
    document_id: str
    trace_id: str
    status: DocumentStatus
    document_type: str
    classifier_confidence: float
    route_used: str
    backend_name: str
    confidence: ConfidenceBreakdown
    review_reasons: list[str] = Field(default_factory=list)
    validation_results: list[ValidationResult] = Field(default_factory=list)
    fields: dict[str, Any] = Field(default_factory=dict)
    line_items: list[dict[str, Any]] = Field(default_factory=list)
    evidence_count: int = 0
    attempts: int = 1
    total_duration_ms: int = 0
    estimated_cost_usd: float = 0.0


def _select_route(parsed: ParsedDocument, config: AppConfig) -> str:
    """Choose processing route based on document signals (Section 35)."""
    has_scanned = any(p.is_likely_scanned for p in parsed.pages)
    if has_scanned and config.routing.enable_multimodal_fallback:
        if TesseractOCRParser.is_available():
            return "ocr_fallback"
        if config.extraction.vlm_endpoint_url and config.extraction.vlm_model:
            return "multimodal_vlm"
        return "scanned_review_only"
    return "digital_layout"


def process_document(
    document_id: str,
    object_store: ObjectStore,
    metadata_store: MetadataStore,
    config: AppConfig,
    extractor_override: ExtractorBackend | None = None,
) -> PipelineOutcome:
    """Run the full routed pipeline: parse -> classify -> extract -> validate -> route review."""
    t_total = time.perf_counter()
    tracer = PipelineTracer(metadata_store, document_id)
    doc = metadata_store.get_document(document_id)
    if doc is None:
        raise KeyError(f"Document not found: {document_id}")

    # Stage 1: Parse (with optional OCR route when PDF is image-only/scanned)
    with tracer.span("parse") as attrs:
        parser = PyMuPDFParser(min_chars_for_digital_page=config.parsing.min_chars_for_digital_page)
        if doc.content_type == "application/pdf":
            parsed = parse_and_store(
                document_id,
                parser=parser,
                object_store=object_store,
                metadata_store=metadata_store,
                pipeline_version=config.pipeline_version,
            )
            route_used = _select_route(parsed, config)
            if route_used == "ocr_fallback":
                ocr_parser = TesseractOCRParser()
                parsed = parse_and_store(
                    document_id,
                    parser=ocr_parser,
                    object_store=object_store,
                    metadata_store=metadata_store,
                    pipeline_version=config.pipeline_version,
                )
        elif TesseractOCRParser.is_available():
            route_used = "ocr_image"
            parsed = TesseractOCRParser().parse_bytes(document_id, object_store.get_bytes(doc.object_key))
        else:
            route_used = "image_review_only"
            parsed = ParsedDocument(document_id=document_id, parser_name="none", page_count=1, pages=[])
        attrs["route_used"] = route_used
        attrs["page_count"] = parsed.page_count
        attrs["parser"] = parsed.parser_name

    # Stage 2: Classify
    with tracer.span("classify") as attrs:
        t_cls = time.perf_counter()
        classification: ClassificationResult = classify_document(parsed)
        metadata_store.save_classification(document_id, config.pipeline_version, classification)
        metadata_store.update_status(document_id, DocumentStatus.CLASSIFIED)
        metadata_store.record_processing_run(
            ProcessingRunRecord(
                document_id=document_id,
                pipeline_version=config.pipeline_version,
                stage="classify",
                parser_name=classification.method,
                status=DocumentStatus.CLASSIFIED,
                duration_ms=int((time.perf_counter() - t_cls) * 1000),
            )
        )
        attrs["document_type"] = classification.document_type.value
        attrs["confidence"] = classification.confidence

    # Stage 3: Extract (with provider abstraction & bounded retries)
    backend = extractor_override or build_extractor(
        "external_vlm" if route_used == "multimodal_vlm" else config.extraction.default_backend,
        config.extraction,
    )
    page_images: list[bytes] | None = None
    if route_used == "multimodal_vlm" and doc.content_type == "application/pdf":
        page_images = render_pdf_pages(object_store.get_bytes(doc.object_key), dpi=config.parsing.render_dpi, max_pages=4)

    attempts_used = 1
    with tracer.span("extract", {"backend": backend.name}) as attrs:
        t_ext = time.perf_counter()

        def _invoke(attempt: int):
            t_try = time.perf_counter()
            try:
                out = backend.extract(
                    document_id=document_id,
                    document_type=classification.document_type,
                    parsed=parsed,
                    page_images=page_images,
                )
                metadata_store.record_model_invocation(
                    document_id=document_id,
                    pipeline_version=config.pipeline_version,
                    backend_name=backend.name,
                    duration_ms=int((time.perf_counter() - t_try) * 1000),
                    success=True,
                    attempt=attempt,
                    tokens_used=out.tokens_used,
                    estimated_cost_usd=out.estimated_cost_usd,
                )
                return out
            except ProviderBackendError as exc:
                metadata_store.record_model_invocation(
                    document_id=document_id,
                    pipeline_version=config.pipeline_version,
                    backend_name=backend.name,
                    duration_ms=int((time.perf_counter() - t_try) * 1000),
                    success=False,
                    attempt=attempt,
                    error_category=exc.category,
                    error_message=str(exc),
                )
                METRICS.inc("docufoundry_provider_errors_total", {"backend": backend.name, "category": exc.category})
                raise

        def _on_retry(attempt: int, exc: Exception) -> None:
            METRICS.inc("docufoundry_retries_total", {"backend": backend.name})
            _LOGGER.warning(
                "Retrying extraction after transient error",
                extra={"structured": {"document_id": document_id, "attempt": attempt, "error": str(exc)}},
            )

        try:
            extraction, attempts_used = call_with_retry(
                _invoke,
                max_attempts=config.worker.max_attempts,
                base_backoff_seconds=config.worker.base_backoff_seconds,
                on_retry=_on_retry,
            )
        except Exception as exc:
            err = ProcessingError(
                category=getattr(exc, "category", "PROVIDER_FAILURE"),
                retryable=bool(getattr(exc, "retryable", False)),
                message=str(exc),
            )
            metadata_store.update_status(document_id, DocumentStatus.FAILED, error=err)
            metadata_store.record_processing_run(
                ProcessingRunRecord(
                    document_id=document_id,
                    pipeline_version=config.pipeline_version,
                    stage="extract",
                    parser_name=backend.name,
                    status=DocumentStatus.FAILED,
                    duration_ms=int((time.perf_counter() - t_ext) * 1000),
                    error=err,
                )
            )
            METRICS.inc("docufoundry_documents_total", {"status": DocumentStatus.FAILED.value})
            raise

        metadata_store.update_status(document_id, DocumentStatus.EXTRACTED)
        metadata_store.record_processing_run(
            ProcessingRunRecord(
                document_id=document_id,
                pipeline_version=config.pipeline_version,
                stage="extract",
                parser_name=backend.name,
                status=DocumentStatus.EXTRACTED,
                duration_ms=int((time.perf_counter() - t_ext) * 1000),
            )
        )
        attrs["attempts"] = attempts_used
        attrs["evidence_count"] = len(extraction.evidence)

    # Stage 4: Deterministic Validation + Multi-Signal Confidence
    with tracer.span("validate") as attrs:
        t_val = time.perf_counter()
        validation_results: list[ValidationResult] = []
        validation_results.append(
            validate_schema(classification.document_type, extraction.fields, extraction.line_items)
        )
        validation_results.extend(
            validate_fields(
                classification.document_type,
                extraction.fields,
                evidence=extraction.evidence,
                parsed=parsed,
            )
        )
        validation_results.extend(
            validate_arithmetic(
                classification.document_type,
                extraction.fields,
                line_items=extraction.line_items,
                tolerance=config.routing.arithmetic_tolerance,
            )
        )

        ocr_quality = estimate_ocr_quality(parsed)
        req_fields = REQUIRED_BY_TYPE.get(classification.document_type, ())
        if req_fields:
            ev_fields = {ev.field for ev in extraction.evidence}
            covered = sum(1 for k in req_fields if k in ev_fields)
            evidence_ratio = covered / len(req_fields)
        else:
            evidence_ratio = 0.0

        confidence = compute_confidence(
            model_confidence=extraction.model_confidence,
            classifier_confidence=classification.confidence,
            ocr_quality=ocr_quality,
            validation_results=validation_results,
            evidence_ratio=evidence_ratio,
        )
        has_scanned = any(p.is_likely_scanned for p in parsed.pages) or route_used == "image_review_only"
        review_reasons = evaluate_review_triggers(
            classifier_confidence=classification.confidence,
            confidence=confidence,
            validation_results=validation_results,
            has_likely_scanned_page=has_scanned,
            config=config.routing,
        )

        final_status = DocumentStatus.REVIEW_REQUIRED if review_reasons else DocumentStatus.APPROVED
        metadata_store.save_extraction_bundle(
            document_id=document_id,
            pipeline_version=config.pipeline_version,
            document_type=classification.document_type,
            backend_name=extraction.backend_name,
            route_used=route_used,
            fields=extraction.fields,
            line_items=extraction.line_items,
            evidence=extraction.evidence,
            validation_results=validation_results,
            confidence=confidence,
            final_status=final_status,
            estimated_cost_usd=extraction.estimated_cost_usd,
            tokens_used=extraction.tokens_used,
        )
        metadata_store.update_status(document_id, final_status)
        if review_reasons:
            metadata_store.upsert_review_task(document_id, review_reasons)
        else:
            metadata_store.resolve_review_task(document_id, status="AUTO_APPROVED")

        val_ms = int((time.perf_counter() - t_val) * 1000)
        metadata_store.record_processing_run(
            ProcessingRunRecord(
                document_id=document_id,
                pipeline_version=config.pipeline_version,
                stage="validate",
                parser_name="deterministic_rules",
                status=final_status,
                duration_ms=val_ms,
            )
        )
        attrs["final_status"] = final_status.value
        attrs["confidence"] = confidence.final_score
        attrs["fail_count"] = sum(1 for r in validation_results if r.status == "FAIL")

    total_ms = int((time.perf_counter() - t_total) * 1000)
    METRICS.inc("docufoundry_documents_total", {"status": final_status.value})
    METRICS.observe_latency("end_to_end", total_ms)

    _LOGGER.info(
        "Document processed",
        extra={
            "structured": {
                "document_id": document_id,
                "trace_id": tracer.trace_id,
                "status": final_status.value,
                "document_type": classification.document_type.value,
                "route_used": route_used,
                "confidence": confidence.final_score,
                "duration_ms": total_ms,
            }
        },
    )

    return PipelineOutcome(
        document_id=document_id,
        trace_id=tracer.trace_id,
        status=final_status,
        document_type=classification.document_type.value,
        classifier_confidence=classification.confidence,
        route_used=route_used,
        backend_name=extraction.backend_name,
        confidence=confidence,
        review_reasons=review_reasons,
        validation_results=validation_results,
        fields=extraction.fields,
        line_items=extraction.line_items,
        evidence_count=len(extraction.evidence),
        attempts=attempts_used,
        total_duration_ms=total_ms,
        estimated_cost_usd=extraction.estimated_cost_usd,
    )


def run_worker_once(
    object_store: ObjectStore,
    metadata_store: MetadataStore,
    config: AppConfig,
) -> PipelineOutcome | None:
    """Claim and process a single queued job from the durable jobs table."""
    job = metadata_store.claim_next_job()
    if job is None:
        return None
    job_id = int(job["job_id"])
    document_id = str(job["document_id"])
    try:
        outcome = process_document(document_id, object_store, metadata_store, config)
        metadata_store.complete_job(job_id, status="COMPLETED")
        return outcome
    except Exception as exc:
        retryable = bool(getattr(exc, "retryable", False))
        if retryable and int(job["attempts"]) < int(job["max_attempts"]):
            metadata_store.complete_job(job_id, status="QUEUED", last_error=str(exc))
        else:
            metadata_store.complete_job(job_id, status="FAILED", last_error=str(exc))
        return None
