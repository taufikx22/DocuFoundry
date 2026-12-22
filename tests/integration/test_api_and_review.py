"""Integration tests covering the full FastAPI contract, review loop, Q&A, worker, and metrics."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from docufoundry.api.app import create_app
from docufoundry.config import AppConfig, MetadataConfig, StorageConfig
from docufoundry.ingestion.uploader import ingest_document
from docufoundry.orchestration.jobs import run_worker_once
from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import LocalObjectStore


def _make_client(tmp_path: Path) -> TestClient:
    cfg = AppConfig(
        storage=StorageConfig(backend="local", local_dir=tmp_path / "obj"),
        metadata=MetadataConfig(db_path=tmp_path / "meta.db"),
    )
    return TestClient(create_app(config=cfg))


def test_full_api_upload_review_ask_analytics_flow(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    assert client.get("/health").json() == {"status": "ok"}

    # Upload arithmetic-mismatch invoice synchronously -> REVIEW_REQUIRED
    mismatch_bytes = Path("data/samples/invoice_023.pdf").read_bytes()
    resp = client.post(
        "/documents?sync=true",
        files={"file": ("invoice_023.pdf", mismatch_bytes, "application/pdf")},
    )
    assert resp.status_code == 202
    data = resp.json()
    doc_id = data["document_id"]
    assert data["status"] == "REVIEW_REQUIRED"

    # Evidence, lineage, trace, and rendered page image work
    assert client.get(f"/documents/{doc_id}/status").json()["status"] == "REVIEW_REQUIRED"
    assert len(client.get(f"/documents/{doc_id}/evidence").json()["evidence"]) > 0
    assert len(client.get(f"/documents/{doc_id}/lineage").json()["lineage"]) > 0
    assert len(client.get(f"/documents/{doc_id}/trace").json()["spans"]) >= 4
    img_resp = client.get(f"/documents/{doc_id}/pages/1/image")
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"] == "image/png"
    assert img_resp.content.startswith(b"\x89PNG")

    # Document appears in review queue
    queue = client.get("/review/queue").json()
    assert any(item["document_id"] == doc_id for item in queue)

    # Grounded Q&A answers with citations and refuses ungrounded questions
    ans = client.post(f"/documents/{doc_id}/ask", json={"question": "What was the total amount?"}).json()
    assert ans["grounded"] is True
    assert len(ans["citations"]) == 1
    ungrounded = client.post(f"/documents/{doc_id}/ask", json={"question": "Who is the CEO of Mars?"}).json()
    assert ungrounded["grounded"] is False

    # Reviewer corrects and approves
    rev = client.post(
        f"/documents/{doc_id}/review",
        json={"action": "correct", "reviewer": "alice", "corrections": {"total": "1000.00"}, "reason": "Manual fix"},
    ).json()
    assert rev["status"] == "APPROVED"
    assert client.get(f"/documents/{doc_id}/result").json()["fields"]["total"] == "1000.00"

    # Analytics & Prometheus metrics respond with live data
    analytics = client.get("/analytics/summary").json()
    assert analytics["total_documents"] == 1
    assert analytics["auto_approval_rate"] == 1.0
    metrics_text = client.get("/metrics").text
    assert "docufoundry_documents_total" in metrics_text


def test_async_worker_queue_roundtrip(tmp_path: Path) -> None:
    cfg = AppConfig(
        storage=StorageConfig(backend="local", local_dir=tmp_path / "obj"),
        metadata=MetadataConfig(db_path=tmp_path / "meta.db"),
    )
    obj = LocalObjectStore(cfg.storage.local_dir)
    meta = MetadataStore(cfg.metadata.db_path)

    ing = ingest_document(Path("data/samples/invoice_001.pdf"), obj, meta)
    meta.enqueue_job(ing.document.document_id, cfg.pipeline_version)
    outcome = run_worker_once(obj, meta, cfg)
    assert outcome is not None
    assert outcome.status.value == "APPROVED"
    assert run_worker_once(obj, meta, cfg) is None
