"""PostgreSQL warehouse DDL matching the local SQLite schema (Section 46).

Ready to execute via psycopg when Docker/managed PostgreSQL is enabled.
"""

POSTGRES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    document_id        TEXT PRIMARY KEY,
    sha256             TEXT NOT NULL UNIQUE,
    filename           TEXT NOT NULL,
    content_type       TEXT NOT NULL,
    size_bytes         BIGINT NOT NULL,
    page_count         INTEGER NOT NULL,
    object_key         TEXT NOT NULL,
    storage_uri        TEXT NOT NULL,
    source_id          TEXT,
    status             TEXT NOT NULL,
    error_json         JSONB,
    source_metadata    JSONB NOT NULL DEFAULT '{}'::jsonb,
    ingested_at        TIMESTAMPTZ NOT NULL,
    updated_at         TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS pages (
    document_id        TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    page_number        INTEGER NOT NULL,
    width_pt           DOUBLE PRECISION NOT NULL,
    height_pt          DOUBLE PRECISION NOT NULL,
    char_count         INTEGER NOT NULL,
    is_likely_scanned  BOOLEAN NOT NULL,
    PRIMARY KEY (document_id, page_number)
);

CREATE TABLE IF NOT EXISTS processing_runs (
    run_id             BIGSERIAL PRIMARY KEY,
    document_id        TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    pipeline_version   TEXT NOT NULL,
    stage              TEXT NOT NULL,
    parser_name        TEXT,
    status             TEXT NOT NULL,
    duration_ms        INTEGER NOT NULL,
    artifact_key       TEXT,
    error_json         JSONB,
    created_at         TIMESTAMPTZ NOT NULL,
    UNIQUE (document_id, pipeline_version, stage)
);

CREATE TABLE IF NOT EXISTS invoice_headers (
    document_id        TEXT PRIMARY KEY REFERENCES documents(document_id) ON DELETE CASCADE,
    pipeline_version   TEXT NOT NULL,
    invoice_number     TEXT,
    invoice_date       DATE,
    due_date           DATE,
    vendor_name        TEXT,
    currency           TEXT,
    subtotal           NUMERIC(14, 2),
    tax                NUMERIC(14, 2),
    total              NUMERIC(14, 2),
    status             TEXT NOT NULL,
    overall_confidence DOUBLE PRECISION NOT NULL,
    updated_at         TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS invoice_line_items (
    document_id        TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    line_index         INTEGER NOT NULL,
    description        TEXT NOT NULL,
    quantity           NUMERIC(14, 4) NOT NULL,
    unit_price         NUMERIC(14, 2) NOT NULL,
    line_total         NUMERIC(14, 2) NOT NULL,
    PRIMARY KEY (document_id, line_index)
);
"""


def init_postgres_schema(dsn: str) -> None:
    """Apply the PostgreSQL schema using psycopg (requires optional `postgres` extra)."""
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError(
            "psycopg is required for PostgreSQL support. Install with: uv sync --extra postgres"
        ) from exc

    with psycopg.connect(dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(POSTGRES_SCHEMA_SQL)
