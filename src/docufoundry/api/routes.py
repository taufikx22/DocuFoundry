"""REST API endpoints for ingestion, extraction results, evidence, review, Q&A, analytics, and metrics."""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import PlainTextResponse, Response

from docufoundry.api.schemas import (
    AskRequest,
    BatchUploadRequest,
    StatusResponse,
    UploadResponse,
)
from docufoundry.evidence.lineage import build_lineage_records
from docufoundry.evidence.regions import FieldEvidence
from docufoundry.ingestion.metadata import DocumentStatus
from docufoundry.ingestion.uploader import IngestionError, ingest_document
from docufoundry.observability.metrics import METRICS
from docufoundry.orchestration.jobs import process_document, run_worker_once
from docufoundry.preprocessing.pdf import render_pdf_page_png
from docufoundry.qa import answer_question
from docufoundry.review.decisions import ReviewDecisionRequest, apply_review_decision

router = APIRouter()


def _deps(request: Request):
    return request.app.state.config, request.app.state.object_store, request.app.state.metadata_store


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/documents", response_model=UploadResponse, status_code=202)
async def upload_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    sync: bool = Query(default=False, description="Process immediately inside request if true."),
) -> UploadResponse:
    cfg, object_store, metadata_store = _deps(request)
    suffix = Path(file.filename or "upload.pdf").suffix or ".pdf"
    content = await file.read()

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        res = ingest_document(
            tmp_path,
            object_store=object_store,
            metadata_store=metadata_store,
            config=cfg.ingestion,
            source_metadata={"original_filename": file.filename},
        )
    except IngestionError as exc:
        raise HTTPException(status_code=400, detail={"category": exc.category, "message": str(exc)}) from exc
    finally:
        tmp_path.unlink(missing_ok=True)

    doc = res.document
    job_id: int | None = None
    if not res.is_duplicate:
        if sync:
            outcome = process_document(doc.document_id, object_store, metadata_store, cfg)
            return UploadResponse(
                document_id=doc.document_id,
                filename=file.filename or doc.filename,
                status=outcome.status.value,
                is_duplicate=False,
            )
        job_id = metadata_store.enqueue_job(
            doc.document_id, cfg.pipeline_version, max_attempts=cfg.worker.max_attempts
        )
        background_tasks.add_task(run_worker_once, object_store, metadata_store, cfg)
        status = "QUEUED"
    else:
        status = doc.status.value

    return UploadResponse(
        document_id=doc.document_id,
        filename=file.filename or doc.filename,
        status=status,
        is_duplicate=res.is_duplicate,
        job_id=job_id,
    )


@router.post("/documents/batch", status_code=202)
def upload_batch(
    payload: BatchUploadRequest,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    cfg, object_store, metadata_store = _deps(request)
    items = []
    for raw_path in payload.paths:
        try:
            res = ingest_document(raw_path, object_store, metadata_store, config=cfg.ingestion)
            job_id = None
            if not res.is_duplicate:
                job_id = metadata_store.enqueue_job(
                    res.document.document_id, cfg.pipeline_version, max_attempts=cfg.worker.max_attempts
                )
                background_tasks.add_task(run_worker_once, object_store, metadata_store, cfg)
            items.append(
                {
                    "path": raw_path,
                    "document_id": res.document.document_id,
                    "is_duplicate": res.is_duplicate,
                    "job_id": job_id,
                }
            )
        except IngestionError as exc:
            items.append({"path": raw_path, "error": exc.category, "message": str(exc)})
    return {"submitted": len(items), "items": items}


@router.get("/documents")
def list_documents(
    request: Request,
    status: str | None = Query(default=None),
) -> list[dict[str, object]]:
    _cfg, _object_store, metadata_store = _deps(request)
    filter_status = DocumentStatus(status) if status else None
    docs = metadata_store.list_documents(status=filter_status)
    return [d.model_dump(mode="json") for d in docs]


@router.get("/documents/{document_id}")
def get_document(document_id: str, request: Request) -> dict[str, object]:
    _cfg, _object_store, metadata_store = _deps(request)
    doc = metadata_store.get_document(document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return {
        "document": doc.model_dump(mode="json"),
        "pages": [p.model_dump(mode="json") for p in metadata_store.get_pages(document_id)],
        "artifacts": metadata_store.get_artifacts(document_id),
        "classification": (
            cls.model_dump(mode="json")
            if (cls := metadata_store.get_classification(document_id))
            else None
        ),
    }


@router.get("/documents/{document_id}/status", response_model=StatusResponse)
def get_status(document_id: str, request: Request) -> StatusResponse:
    _cfg, _object_store, metadata_store = _deps(request)
    doc = metadata_store.get_document(document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return StatusResponse(
        document_id=doc.document_id,
        status=doc.status.value,
        page_count=doc.page_count,
        error=doc.error.model_dump() if doc.error else None,
        updated_at=doc.updated_at.isoformat(),
    )


@router.get("/documents/{document_id}/result")
def get_result(document_id: str, request: Request) -> dict[str, object]:
    _cfg, _object_store, metadata_store = _deps(request)
    result = metadata_store.get_latest_result(document_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Extraction result not available yet")
    return result


@router.get("/documents/{document_id}/evidence")
def get_evidence(document_id: str, request: Request) -> dict[str, object]:
    _cfg, _object_store, metadata_store = _deps(request)
    result = metadata_store.get_latest_result(document_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Evidence not available yet")
    return {"document_id": document_id, "evidence": result["evidence"]}


@router.get("/documents/{document_id}/lineage")
def get_lineage(document_id: str, request: Request) -> dict[str, object]:
    _cfg, _object_store, metadata_store = _deps(request)
    result = metadata_store.get_latest_result(document_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Lineage not available yet")
    ev_objs = [FieldEvidence.model_validate(ev) for ev in result["evidence"]]
    lineage = build_lineage_records(
        document_id=document_id,
        source_sha256=result["source_sha256"] or "",
        pipeline_version=result["pipeline_version"],
        backend_name=result["backend_name"],
        evidence=ev_objs,
        extraction_id=result["extraction_id"],
    )
    return {"document_id": document_id, "lineage": [ln.model_dump() for ln in lineage]}


@router.get("/documents/{document_id}/pages/{page_number}/image")
def get_page_image(document_id: str, page_number: int, request: Request) -> Response:
    cfg, object_store, metadata_store = _deps(request)
    doc = metadata_store.get_document(document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    raw = object_store.get_bytes(doc.object_key)
    if doc.content_type in {"image/png", "image/jpeg"}:
        return Response(content=raw, media_type=doc.content_type)
    try:
        png = render_pdf_page_png(raw, page_number=page_number, dpi=cfg.parsing.render_dpi)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(content=png, media_type="image/png")


@router.get("/documents/{document_id}/trace")
def get_trace(document_id: str, request: Request) -> dict[str, object]:
    _cfg, _object_store, metadata_store = _deps(request)
    return {"document_id": document_id, "spans": metadata_store.get_trace_spans(document_id)}


@router.post("/documents/{document_id}/review")
def submit_review(
    document_id: str,
    decision: ReviewDecisionRequest,
    request: Request,
) -> dict[str, object]:
    _cfg, _object_store, metadata_store = _deps(request)
    try:
        return apply_review_decision(document_id, decision, metadata_store)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/documents/{document_id}/ask")
def ask_document(document_id: str, payload: AskRequest, request: Request) -> dict[str, object]:
    _cfg, _object_store, metadata_store = _deps(request)
    if metadata_store.get_document(document_id) is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return answer_question(document_id, payload.question, metadata_store).model_dump()


@router.get("/review/queue")
def review_queue(request: Request, status: str = Query(default="OPEN")) -> list[dict[str, object]]:
    _cfg, _object_store, metadata_store = _deps(request)
    return metadata_store.list_review_tasks(status=status)


@router.get("/analytics/summary")
def analytics_summary(request: Request) -> dict[str, object]:
    _cfg, _object_store, metadata_store = _deps(request)
    return metadata_store.analytics_summary()


@router.get("/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    return METRICS.render_prometheus()
