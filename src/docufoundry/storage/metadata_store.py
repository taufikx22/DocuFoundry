"""SQLite metadata store implementing the full DocuFoundry relational warehouse schema.

Entities mirror Section 46 of the spec:
  - documents (unique sha256 for exact deduplication)
  - pages
  - processing_runs (unique document_id + pipeline_version + stage for idempotency)
  - artifacts
  - document_classifications
  - extractions (unique document_id + pipeline_version for idempotency)
  - extracted_fields
  - field_evidence
  - validation_results
  - review_tasks
  - review_decisions
  - model_invocations
  - invoice_headers
  - invoice_line_items
  - jobs (durable V1 async processing queue)
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from docufoundry.classification.base import ClassificationResult, DocumentType
from docufoundry.evidence.regions import FieldEvidence
from docufoundry.ingestion.metadata import (
    DocumentRecord,
    DocumentStatus,
    PageRecord,
    ProcessingError,
    ProcessingRunRecord,
)
from docufoundry.validation.confidence import ConfidenceBreakdown
from docufoundry.validation.fields import ValidationResult

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    document_id       TEXT PRIMARY KEY,
    sha256            TEXT NOT NULL UNIQUE,
    filename          TEXT NOT NULL,
    content_type      TEXT NOT NULL,
    size_bytes        INTEGER NOT NULL,
    page_count        INTEGER NOT NULL,
    object_key        TEXT NOT NULL,
    storage_uri       TEXT NOT NULL,
    source_id         TEXT,
    status            TEXT NOT NULL,
    error_json        TEXT,
    source_metadata   TEXT NOT NULL DEFAULT '{}',
    ingested_at       TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);

CREATE TABLE IF NOT EXISTS pages (
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    page_number       INTEGER NOT NULL,
    width_pt          REAL NOT NULL,
    height_pt         REAL NOT NULL,
    char_count        INTEGER NOT NULL,
    is_likely_scanned INTEGER NOT NULL,
    PRIMARY KEY (document_id, page_number)
);

CREATE TABLE IF NOT EXISTS processing_runs (
    run_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    pipeline_version  TEXT NOT NULL,
    stage             TEXT NOT NULL,
    parser_name       TEXT,
    status            TEXT NOT NULL,
    duration_ms       INTEGER NOT NULL,
    artifact_key      TEXT,
    error_json        TEXT,
    created_at        TEXT NOT NULL,
    UNIQUE (document_id, pipeline_version, stage)
);

CREATE TABLE IF NOT EXISTS artifacts (
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    artifact_type     TEXT NOT NULL,
    pipeline_version  TEXT NOT NULL,
    object_key        TEXT NOT NULL,
    storage_uri       TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    PRIMARY KEY (document_id, artifact_type, pipeline_version)
);

CREATE TABLE IF NOT EXISTS document_classifications (
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    pipeline_version  TEXT NOT NULL,
    document_type     TEXT NOT NULL,
    confidence        REAL NOT NULL,
    signals_json      TEXT NOT NULL DEFAULT '[]',
    method            TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    PRIMARY KEY (document_id, pipeline_version)
);

CREATE TABLE IF NOT EXISTS extractions (
    extraction_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    pipeline_version  TEXT NOT NULL,
    document_type     TEXT NOT NULL,
    backend_name      TEXT NOT NULL,
    route_used        TEXT NOT NULL,
    confidence_json   TEXT NOT NULL,
    overall_confidence REAL NOT NULL,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    tokens_used       INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL,
    UNIQUE (document_id, pipeline_version)
);

CREATE TABLE IF NOT EXISTS extracted_fields (
    extraction_id     INTEGER NOT NULL REFERENCES extractions(extraction_id) ON DELETE CASCADE,
    field_name        TEXT NOT NULL,
    field_value       TEXT,
    PRIMARY KEY (extraction_id, field_name)
);

CREATE TABLE IF NOT EXISTS field_evidence (
    evidence_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    extraction_id     INTEGER NOT NULL REFERENCES extractions(extraction_id) ON DELETE CASCADE,
    field_name        TEXT NOT NULL,
    field_value       TEXT NOT NULL,
    page_number       INTEGER NOT NULL,
    bbox_x0           REAL NOT NULL,
    bbox_y0           REAL NOT NULL,
    bbox_x1           REAL NOT NULL,
    bbox_y1           REAL NOT NULL,
    source_method     TEXT NOT NULL,
    confidence        REAL NOT NULL,
    snippet           TEXT
);

CREATE TABLE IF NOT EXISTS validation_results (
    validation_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    extraction_id     INTEGER NOT NULL REFERENCES extractions(extraction_id) ON DELETE CASCADE,
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    rule_name         TEXT NOT NULL,
    status            TEXT NOT NULL,
    field_name        TEXT,
    message           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoice_headers (
    document_id       TEXT PRIMARY KEY REFERENCES documents(document_id) ON DELETE CASCADE,
    pipeline_version  TEXT NOT NULL,
    invoice_number    TEXT,
    invoice_date      TEXT,
    due_date          TEXT,
    vendor_name       TEXT,
    currency          TEXT,
    subtotal          REAL,
    tax               REAL,
    total             REAL,
    status            TEXT NOT NULL,
    overall_confidence REAL NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoice_line_items (
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    line_index        INTEGER NOT NULL,
    description       TEXT NOT NULL,
    quantity          REAL NOT NULL,
    unit_price        REAL NOT NULL,
    line_total        REAL NOT NULL,
    PRIMARY KEY (document_id, line_index)
);

CREATE TABLE IF NOT EXISTS review_tasks (
    task_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id       TEXT NOT NULL UNIQUE REFERENCES documents(document_id) ON DELETE CASCADE,
    status            TEXT NOT NULL,
    reasons_json      TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    resolved_at       TEXT
);

CREATE TABLE IF NOT EXISTS review_decisions (
    decision_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    action            TEXT NOT NULL,
    reviewer          TEXT NOT NULL,
    reason            TEXT,
    corrections_json  TEXT NOT NULL DEFAULT '{}',
    original_json     TEXT NOT NULL DEFAULT '{}',
    pipeline_version  TEXT NOT NULL,
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_invocations (
    invocation_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    pipeline_version  TEXT NOT NULL,
    backend_name      TEXT NOT NULL,
    duration_ms       INTEGER NOT NULL,
    tokens_used       INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    attempt           INTEGER NOT NULL DEFAULT 1,
    success           INTEGER NOT NULL,
    error_category    TEXT,
    error_message     TEXT,
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id       TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    pipeline_version  TEXT NOT NULL,
    status            TEXT NOT NULL,
    attempts          INTEGER NOT NULL DEFAULT 0,
    max_attempts      INTEGER NOT NULL DEFAULT 3,
    last_error        TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    UNIQUE (document_id, pipeline_version)
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

CREATE TABLE IF NOT EXISTS trace_spans (
    span_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id          TEXT NOT NULL,
    document_id       TEXT NOT NULL,
    stage             TEXT NOT NULL,
    duration_ms       INTEGER NOT NULL,
    status            TEXT NOT NULL,
    attributes_json   TEXT NOT NULL DEFAULT '{}',
    created_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_trace_spans_doc ON trace_spans(document_id);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(str(val).replace(",", ""))
    except ValueError:
        return None


class MetadataStore:
    """Durable SQLite metadata and warehouse repository."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    @staticmethod
    def _row_to_document(row: sqlite3.Row) -> DocumentRecord:
        error = ProcessingError.model_validate_json(row["error_json"]) if row["error_json"] else None
        return DocumentRecord(
            document_id=row["document_id"],
            sha256=row["sha256"],
            filename=row["filename"],
            content_type=row["content_type"],
            size_bytes=row["size_bytes"],
            page_count=row["page_count"],
            object_key=row["object_key"],
            storage_uri=row["storage_uri"],
            source_id=row["source_id"],
            status=DocumentStatus(row["status"]),
            error=error,
            source_metadata=json.loads(row["source_metadata"]),
            ingested_at=datetime.fromisoformat(row["ingested_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    # ---- Documents ----

    def get_by_sha256(self, sha256: str) -> DocumentRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE sha256 = ?", (sha256,)).fetchone()
        return self._row_to_document(row) if row else None

    def get_document(self, document_id: str) -> DocumentRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE document_id = ?", (document_id,)).fetchone()
        return self._row_to_document(row) if row else None

    def list_documents(self, status: DocumentStatus | None = None) -> list[DocumentRecord]:
        with self._connect() as conn:
            if status is not None:
                rows = conn.execute(
                    "SELECT * FROM documents WHERE status = ? ORDER BY ingested_at ASC",
                    (status.value,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM documents ORDER BY ingested_at ASC").fetchall()
        return [self._row_to_document(row) for row in rows]

    def insert_document(self, record: DocumentRecord) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    document_id, sha256, filename, content_type, size_bytes,
                    page_count, object_key, storage_uri, source_id, status,
                    error_json, source_metadata, ingested_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.document_id,
                    record.sha256,
                    record.filename,
                    record.content_type,
                    record.size_bytes,
                    record.page_count,
                    record.object_key,
                    record.storage_uri,
                    record.source_id,
                    record.status.value,
                    record.error.model_dump_json() if record.error else None,
                    json.dumps(record.source_metadata),
                    record.ingested_at.isoformat(),
                    now,
                ),
            )

    def update_status(
        self,
        document_id: str,
        status: DocumentStatus,
        error: ProcessingError | None = None,
        page_count: int | None = None,
    ) -> None:
        now = _utc_now()
        err_json = error.model_dump_json() if error else None
        with self._connect() as conn:
            if page_count is not None:
                conn.execute(
                    """
                    UPDATE documents
                    SET status = ?, error_json = ?, page_count = ?, updated_at = ?
                    WHERE document_id = ?
                    """,
                    (status.value, err_json, page_count, now, document_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE documents
                    SET status = ?, error_json = ?, updated_at = ?
                    WHERE document_id = ?
                    """,
                    (status.value, err_json, now, document_id),
                )

    # ---- Pages & Artifacts ----

    def replace_pages(self, document_id: str, pages: list[PageRecord]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM pages WHERE document_id = ?", (document_id,))
            conn.executemany(
                """
                INSERT INTO pages (
                    document_id, page_number, width_pt, height_pt, char_count, is_likely_scanned
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        document_id,
                        p.page_number,
                        p.width_pt,
                        p.height_pt,
                        p.char_count,
                        int(p.is_likely_scanned),
                    )
                    for p in pages
                ],
            )

    def get_pages(self, document_id: str) -> list[PageRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM pages WHERE document_id = ? ORDER BY page_number ASC",
                (document_id,),
            ).fetchall()
        return [
            PageRecord(
                page_number=row["page_number"],
                width_pt=row["width_pt"],
                height_pt=row["height_pt"],
                char_count=row["char_count"],
                is_likely_scanned=bool(row["is_likely_scanned"]),
            )
            for row in rows
        ]

    def record_artifact(
        self,
        document_id: str,
        artifact_type: str,
        pipeline_version: str,
        object_key: str,
        storage_uri: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO artifacts (
                    document_id, artifact_type, pipeline_version, object_key, storage_uri, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id, artifact_type, pipeline_version)
                DO UPDATE SET object_key = excluded.object_key,
                              storage_uri = excluded.storage_uri,
                              created_at = excluded.created_at
                """,
                (document_id, artifact_type, pipeline_version, object_key, storage_uri, _utc_now()),
            )

    def get_artifacts(self, document_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT artifact_type, pipeline_version, object_key, storage_uri, created_at
                FROM artifacts
                WHERE document_id = ?
                ORDER BY created_at ASC
                """,
                (document_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    # ---- Processing Runs ----

    def record_processing_run(self, run: ProcessingRunRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO processing_runs (
                    document_id, pipeline_version, stage, parser_name, status,
                    duration_ms, artifact_key, error_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id, pipeline_version, stage)
                DO UPDATE SET parser_name = excluded.parser_name,
                              status = excluded.status,
                              duration_ms = excluded.duration_ms,
                              artifact_key = excluded.artifact_key,
                              error_json = excluded.error_json,
                              created_at = excluded.created_at
                """,
                (
                    run.document_id,
                    run.pipeline_version,
                    run.stage,
                    run.parser_name,
                    run.status.value,
                    run.duration_ms,
                    run.artifact_key,
                    run.error.model_dump_json() if run.error else None,
                    run.created_at.isoformat(),
                ),
            )

    def get_processing_runs(self, document_id: str) -> list[ProcessingRunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM processing_runs WHERE document_id = ? ORDER BY run_id ASC",
                (document_id,),
            ).fetchall()
        return [
            ProcessingRunRecord(
                document_id=row["document_id"],
                pipeline_version=row["pipeline_version"],
                stage=row["stage"],
                parser_name=row["parser_name"],
                status=DocumentStatus(row["status"]),
                duration_ms=row["duration_ms"],
                artifact_key=row["artifact_key"],
                error=ProcessingError.model_validate_json(row["error_json"]) if row["error_json"] else None,
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    # ---- Classification ----

    def save_classification(
        self, document_id: str, pipeline_version: str, result: ClassificationResult
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO document_classifications (
                    document_id, pipeline_version, document_type, confidence, signals_json, method, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id, pipeline_version)
                DO UPDATE SET document_type = excluded.document_type,
                              confidence = excluded.confidence,
                              signals_json = excluded.signals_json,
                              method = excluded.method,
                              created_at = excluded.created_at
                """,
                (
                    document_id,
                    pipeline_version,
                    result.document_type.value,
                    result.confidence,
                    json.dumps(result.matched_signals),
                    result.method,
                    _utc_now(),
                ),
            )

    def get_classification(self, document_id: str) -> ClassificationResult | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM document_classifications
                WHERE document_id = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (document_id,),
            ).fetchone()
        if row is None:
            return None
        return ClassificationResult(
            document_type=DocumentType(row["document_type"]),
            confidence=row["confidence"],
            matched_signals=json.loads(row["signals_json"]),
            method=row["method"],
        )

    # ---- Extractions, Evidence, Validations, Warehouse Mart ----

    def save_extraction_bundle(
        self,
        document_id: str,
        pipeline_version: str,
        document_type: DocumentType,
        backend_name: str,
        route_used: str,
        fields: dict[str, Any],
        line_items: list[dict[str, Any]],
        evidence: list[FieldEvidence],
        validation_results: list[ValidationResult],
        confidence: ConfidenceBreakdown,
        final_status: DocumentStatus,
        estimated_cost_usd: float = 0.0,
        tokens_used: int = 0,
    ) -> int:
        now = _utc_now()
        with self._connect() as conn:
            # Upsert extraction idempotently by (document_id, pipeline_version)
            existing = conn.execute(
                "SELECT extraction_id FROM extractions WHERE document_id = ? AND pipeline_version = ?",
                (document_id, pipeline_version),
            ).fetchone()
            if existing is not None:
                extraction_id = int(existing["extraction_id"])
                conn.execute("DELETE FROM extracted_fields WHERE extraction_id = ?", (extraction_id,))
                conn.execute("DELETE FROM field_evidence WHERE extraction_id = ?", (extraction_id,))
                conn.execute("DELETE FROM validation_results WHERE extraction_id = ?", (extraction_id,))
                conn.execute(
                    """
                    UPDATE extractions
                    SET document_type = ?, backend_name = ?, route_used = ?,
                        confidence_json = ?, overall_confidence = ?,
                        estimated_cost_usd = ?, tokens_used = ?, created_at = ?
                    WHERE extraction_id = ?
                    """,
                    (
                        document_type.value,
                        backend_name,
                        route_used,
                        confidence.model_dump_json(),
                        confidence.final_score,
                        estimated_cost_usd,
                        tokens_used,
                        now,
                        extraction_id,
                    ),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO extractions (
                        document_id, pipeline_version, document_type, backend_name,
                        route_used, confidence_json, overall_confidence,
                        estimated_cost_usd, tokens_used, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document_id,
                        pipeline_version,
                        document_type.value,
                        backend_name,
                        route_used,
                        confidence.model_dump_json(),
                        confidence.final_score,
                        estimated_cost_usd,
                        tokens_used,
                        now,
                    ),
                )
                extraction_id = int(cur.lastrowid)

            conn.executemany(
                "INSERT INTO extracted_fields (extraction_id, field_name, field_value) VALUES (?, ?, ?)",
                [
                    (extraction_id, key, None if val is None else str(val))
                    for key, val in fields.items()
                ],
            )
            conn.executemany(
                """
                INSERT INTO field_evidence (
                    extraction_id, field_name, field_value, page_number,
                    bbox_x0, bbox_y0, bbox_x1, bbox_y1, source_method, confidence, snippet
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        extraction_id,
                        ev.field,
                        ev.value,
                        ev.page,
                        ev.bbox[0],
                        ev.bbox[1],
                        ev.bbox[2],
                        ev.bbox[3],
                        ev.source_method,
                        ev.confidence,
                        ev.snippet,
                    )
                    for ev in evidence
                ],
            )
            conn.executemany(
                """
                INSERT INTO validation_results (
                    extraction_id, document_id, rule_name, status, field_name, message
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (extraction_id, document_id, vr.rule_name, vr.status, vr.field_name, vr.message)
                    for vr in validation_results
                ],
            )

            if document_type == DocumentType.INVOICE:
                conn.execute(
                    """
                    INSERT INTO invoice_headers (
                        document_id, pipeline_version, invoice_number, invoice_date,
                        due_date, vendor_name, currency, subtotal, tax, total,
                        status, overall_confidence, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(document_id)
                    DO UPDATE SET pipeline_version = excluded.pipeline_version,
                                  invoice_number = excluded.invoice_number,
                                  invoice_date = excluded.invoice_date,
                                  due_date = excluded.due_date,
                                  vendor_name = excluded.vendor_name,
                                  currency = excluded.currency,
                                  subtotal = excluded.subtotal,
                                  tax = excluded.tax,
                                  total = excluded.total,
                                  status = excluded.status,
                                  overall_confidence = excluded.overall_confidence,
                                  updated_at = excluded.updated_at
                    """,
                    (
                        document_id,
                        pipeline_version,
                        fields.get("invoice_number"),
                        fields.get("invoice_date"),
                        fields.get("due_date"),
                        fields.get("vendor_name"),
                        fields.get("currency"),
                        _safe_float(fields.get("subtotal")),
                        _safe_float(fields.get("tax")),
                        _safe_float(fields.get("total")),
                        final_status.value,
                        confidence.final_score,
                        now,
                    ),
                )
                conn.execute("DELETE FROM invoice_line_items WHERE document_id = ?", (document_id,))
                if line_items:
                    conn.executemany(
                        """
                        INSERT INTO invoice_line_items (
                            document_id, line_index, description, quantity, unit_price, line_total
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        [
                            (
                                document_id,
                                idx,
                                str(item.get("description", "")),
                                float(item.get("quantity", 0)),
                                _safe_float(item.get("unit_price")) or 0.0,
                                _safe_float(item.get("line_total")) or 0.0,
                            )
                            for idx, item in enumerate(line_items)
                        ],
                    )
        return extraction_id

    def get_latest_result(self, document_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            ext = conn.execute(
                """
                SELECT * FROM extractions
                WHERE document_id = ?
                ORDER BY extraction_id DESC LIMIT 1
                """,
                (document_id,),
            ).fetchone()
            if ext is None:
                return None

            extraction_id = int(ext["extraction_id"])
            field_rows = conn.execute(
                "SELECT field_name, field_value FROM extracted_fields WHERE extraction_id = ?",
                (extraction_id,),
            ).fetchall()
            ev_rows = conn.execute(
                "SELECT * FROM field_evidence WHERE extraction_id = ? ORDER BY evidence_id ASC",
                (extraction_id,),
            ).fetchall()
            val_rows = conn.execute(
                "SELECT rule_name, status, field_name, message FROM validation_results WHERE extraction_id = ?",
                (extraction_id,),
            ).fetchall()
            line_rows = conn.execute(
                """
                SELECT line_index, description, quantity, unit_price, line_total
                FROM invoice_line_items
                WHERE document_id = ?
                ORDER BY line_index ASC
                """,
                (document_id,),
            ).fetchall()
            doc_row = conn.execute(
                "SELECT status, sha256 FROM documents WHERE document_id = ?",
                (document_id,),
            ).fetchone()

        return {
            "document_id": document_id,
            "source_sha256": doc_row["sha256"] if doc_row else None,
            "status": doc_row["status"] if doc_row else None,
            "extraction_id": extraction_id,
            "pipeline_version": ext["pipeline_version"],
            "document_type": ext["document_type"],
            "backend_name": ext["backend_name"],
            "route_used": ext["route_used"],
            "confidence": ext["overall_confidence"],
            "confidence_breakdown": json.loads(ext["confidence_json"]),
            "estimated_cost_usd": ext["estimated_cost_usd"],
            "tokens_used": ext["tokens_used"],
            "fields": {r["field_name"]: r["field_value"] for r in field_rows},
            "line_items": [dict(r) for r in line_rows],
            "evidence": [
                FieldEvidence(
                    field=r["field_name"],
                    value=r["field_value"],
                    page=r["page_number"],
                    bbox=(r["bbox_x0"], r["bbox_y0"], r["bbox_x1"], r["bbox_y1"]),
                    source_method=r["source_method"],
                    confidence=r["confidence"],
                    snippet=r["snippet"],
                ).model_dump()
                for r in ev_rows
            ],
            "validation": [dict(r) for r in val_rows],
        }

    def apply_review_corrections(
        self, document_id: str, corrections: dict[str, Any], new_status: DocumentStatus
    ) -> None:
        with self._connect() as conn:
            ext = conn.execute(
                "SELECT extraction_id FROM extractions WHERE document_id = ? ORDER BY extraction_id DESC LIMIT 1",
                (document_id,),
            ).fetchone()
            if ext is not None and corrections:
                ext_id = int(ext["extraction_id"])
                for key, val in corrections.items():
                    conn.execute(
                        """
                        INSERT INTO extracted_fields (extraction_id, field_name, field_value)
                        VALUES (?, ?, ?)
                        ON CONFLICT(extraction_id, field_name)
                        DO UPDATE SET field_value = excluded.field_value
                        """,
                        (ext_id, key, None if val is None else str(val)),
                    )
                # Mirror key invoice fields into invoice_headers
                allowed_cols = {
                    "invoice_number", "invoice_date", "due_date",
                    "vendor_name", "currency", "subtotal", "tax", "total",
                }
                sets = []
                params: list[Any] = []
                for key, val in corrections.items():
                    if key in allowed_cols:
                        sets.append(f"{key} = ?")
                        if key in {"subtotal", "tax", "total"}:
                            params.append(_safe_float(val))
                        else:
                            params.append(None if val is None else str(val))
                sets.append("status = ?")
                params.append(new_status.value)
                sets.append("updated_at = ?")
                params.append(_utc_now())
                params.append(document_id)
                conn.execute(
                    f"UPDATE invoice_headers SET {', '.join(sets)} WHERE document_id = ?",
                    params,
                )
            else:
                conn.execute(
                    "UPDATE invoice_headers SET status = ?, updated_at = ? WHERE document_id = ?",
                    (new_status.value, _utc_now(), document_id),
                )
            conn.execute(
                "UPDATE documents SET status = ?, updated_at = ? WHERE document_id = ?",
                (new_status.value, _utc_now(), document_id),
            )

    # ---- Human Review ----

    def upsert_review_task(self, document_id: str, reasons: list[str]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO review_tasks (document_id, status, reasons_json, created_at, resolved_at)
                VALUES (?, 'OPEN', ?, ?, NULL)
                ON CONFLICT(document_id)
                DO UPDATE SET status = 'OPEN', reasons_json = excluded.reasons_json, resolved_at = NULL
                """,
                (document_id, json.dumps(reasons), _utc_now()),
            )

    def resolve_review_task(self, document_id: str, status: str = "RESOLVED") -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE review_tasks SET status = ?, resolved_at = ? WHERE document_id = ?",
                (status, _utc_now(), document_id),
            )

    def list_review_tasks(self, status: str = "OPEN") -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT rt.task_id, rt.document_id, rt.status, rt.reasons_json, rt.created_at,
                       rt.resolved_at, d.filename, d.page_count
                FROM review_tasks rt
                JOIN documents d ON d.document_id = rt.document_id
                WHERE rt.status = ?
                ORDER BY rt.created_at ASC
                """,
                (status,),
            ).fetchall()
        return [
            {
                "task_id": r["task_id"],
                "document_id": r["document_id"],
                "filename": r["filename"],
                "page_count": r["page_count"],
                "status": r["status"],
                "reasons": json.loads(r["reasons_json"]),
                "created_at": r["created_at"],
                "resolved_at": r["resolved_at"],
            }
            for r in rows
        ]

    def record_review_decision(
        self,
        document_id: str,
        action: str,
        reviewer: str,
        pipeline_version: str,
        original_fields: dict[str, Any],
        corrections: dict[str, Any],
        reason: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO review_decisions (
                    document_id, action, reviewer, reason, corrections_json,
                    original_json, pipeline_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document_id,
                    action,
                    reviewer,
                    reason,
                    json.dumps(corrections),
                    json.dumps(original_fields),
                    pipeline_version,
                    _utc_now(),
                ),
            )

    def list_review_decisions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM review_decisions ORDER BY decision_id ASC"
            ).fetchall()
        return [
            {
                "decision_id": r["decision_id"],
                "document_id": r["document_id"],
                "action": r["action"],
                "reviewer": r["reviewer"],
                "reason": r["reason"],
                "original": json.loads(r["original_json"]),
                "corrections": json.loads(r["corrections_json"]),
                "pipeline_version": r["pipeline_version"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # ---- Model Invocations ----

    def record_model_invocation(
        self,
        document_id: str,
        pipeline_version: str,
        backend_name: str,
        duration_ms: int,
        success: bool,
        attempt: int = 1,
        tokens_used: int = 0,
        estimated_cost_usd: float = 0.0,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO model_invocations (
                    document_id, pipeline_version, backend_name, duration_ms,
                    tokens_used, estimated_cost_usd, attempt, success,
                    error_category, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document_id,
                    pipeline_version,
                    backend_name,
                    duration_ms,
                    tokens_used,
                    estimated_cost_usd,
                    attempt,
                    int(success),
                    error_category,
                    error_message,
                    _utc_now(),
                ),
            )

    # ---- Durable Jobs Queue (V1 Async Worker) ----

    def enqueue_job(
        self, document_id: str, pipeline_version: str, max_attempts: int = 3
    ) -> int:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (document_id, pipeline_version, status, attempts, max_attempts, created_at, updated_at)
                VALUES (?, ?, 'QUEUED', 0, ?, ?, ?)
                ON CONFLICT(document_id, pipeline_version)
                DO UPDATE SET status = CASE WHEN jobs.status = 'FAILED' THEN 'QUEUED' ELSE jobs.status END,
                              updated_at = excluded.updated_at
                """,
                (document_id, pipeline_version, max_attempts, now, now),
            )
            row = conn.execute(
                "SELECT job_id FROM jobs WHERE document_id = ? AND pipeline_version = ?",
                (document_id, pipeline_version),
            ).fetchone()
            return int(row["job_id"])

    def claim_next_job(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status = 'QUEUED' ORDER BY job_id ASC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            job_id = int(row["job_id"])
            conn.execute(
                "UPDATE jobs SET status = 'RUNNING', attempts = attempts + 1, updated_at = ? WHERE job_id = ?",
                (_utc_now(), job_id),
            )
            updated = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return dict(updated)

    def complete_job(self, job_id: int, status: str, last_error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, last_error = ?, updated_at = ? WHERE job_id = ?",
                (status, last_error, _utc_now(), job_id),
            )

    # ---- Tracing ----

    def record_trace_span(
        self,
        trace_id: str,
        document_id: str,
        stage: str,
        duration_ms: int,
        status: str,
        attributes: dict[str, Any] | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO trace_spans (
                    trace_id, document_id, stage, duration_ms, status, attributes_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    document_id,
                    stage,
                    duration_ms,
                    status,
                    json.dumps(attributes or {}),
                    _utc_now(),
                ),
            )

    def get_trace_spans(self, document_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM trace_spans WHERE document_id = ? ORDER BY span_id ASC",
                (document_id,),
            ).fetchall()
        return [
            {
                "trace_id": r["trace_id"],
                "document_id": r["document_id"],
                "stage": r["stage"],
                "duration_ms": r["duration_ms"],
                "status": r["status"],
                "attributes": json.loads(r["attributes_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # ---- Analytics Warehouse Queries (Section 31) ----

    def analytics_summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            status_rows = conn.execute(
                "SELECT status, COUNT(*) AS count FROM documents GROUP BY status"
            ).fetchall()
            vendor_rows = conn.execute(
                """
                SELECT
                    COALESCE(vendor_name, 'UNKNOWN') AS vendor_name,
                    COUNT(*) AS invoice_count,
                    ROUND(SUM(COALESCE(total, 0)), 2) AS total_value,
                    ROUND(AVG(COALESCE(total, 0)), 2) AS avg_invoice_value,
                    ROUND(
                        CAST(SUM(CASE WHEN status = 'REVIEW_REQUIRED' THEN 1 ELSE 0 END) AS REAL)
                        / COUNT(*),
                        4
                    ) AS review_rate
                FROM invoice_headers
                GROUP BY vendor_name
                ORDER BY review_rate DESC, invoice_count DESC
                """
            ).fetchall()
            val_fail_rows = conn.execute(
                """
                SELECT rule_name, COALESCE(field_name, '') AS field_name, COUNT(*) AS failures
                FROM validation_results
                WHERE status = 'FAIL'
                GROUP BY rule_name, field_name
                ORDER BY failures DESC
                LIMIT 10
                """
            ).fetchall()
            stage_latency_rows = conn.execute(
                """
                SELECT stage, COUNT(*) AS runs, ROUND(AVG(duration_ms), 2) AS avg_duration_ms
                FROM processing_runs
                GROUP BY stage
                ORDER BY avg_duration_ms DESC
                """
            ).fetchall()
            cost_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS extraction_count,
                    ROUND(SUM(estimated_cost_usd), 6) AS total_estimated_cost_usd,
                    ROUND(AVG(overall_confidence), 4) AS avg_confidence
                FROM extractions
                """
            ).fetchone()
            open_reviews = conn.execute(
                "SELECT COUNT(*) AS count FROM review_tasks WHERE status = 'OPEN'"
            ).fetchone()
            queue_depth = conn.execute(
                "SELECT COUNT(*) AS count FROM jobs WHERE status = 'QUEUED'"
            ).fetchone()

        counts_by_status = {r["status"]: r["count"] for r in status_rows}
        total_docs = sum(counts_by_status.values())
        approved = counts_by_status.get(DocumentStatus.APPROVED.value, 0)
        review_req = counts_by_status.get(DocumentStatus.REVIEW_REQUIRED.value, 0)
        return {
            "total_documents": total_docs,
            "counts_by_status": counts_by_status,
            "auto_approval_rate": round(approved / total_docs, 4) if total_docs else 0.0,
            "review_rate": round(review_req / total_docs, 4) if total_docs else 0.0,
            "open_review_tasks": int(open_reviews["count"]),
            "queued_jobs": int(queue_depth["count"]),
            "avg_confidence": cost_row["avg_confidence"] or 0.0,
            "total_estimated_cost_usd": cost_row["total_estimated_cost_usd"] or 0.0,
            "vendor_review_rates": [dict(r) for r in vendor_rows],
            "top_validation_failures": [dict(r) for r in val_fail_rows],
            "stage_latencies": [dict(r) for r in stage_latency_rows],
        }
