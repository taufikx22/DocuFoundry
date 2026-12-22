# DocuFoundry

Production-oriented multimodal document intelligence and evidence extraction platform implementing the architecture in [7_Multimodal_Document_Intelligence_Platform.md](7_Multimodal_Document_Intelligence_Platform.md).

## Architecture Overview

```text
PDF / Image -> Ingestion (SHA-256 dedupe) -> Object Store (Local or S3/MinIO)
            -> Durable Job Queue -> Parse & Route (PyMuPDF / OCR / optional VLM)
            -> Classify (invoice / purchase_order / receipt / unknown)
            -> Extract (pluggable backends + normalized [0,1] region evidence)
            -> Validate (schema + dates + currency + arithmetic + evidence overlap)
            -> Multi-signal Risk Score -> APPROVED | REVIEW_REQUIRED
            -> Warehouse Tables + Analytics + Grounded Q&A + Prometheus /metrics
```

## Quick Start

```powershell
# 1. Install dependencies
uv sync

# 2. Generate synthetic invoice + mixed evaluation corpora
uv run python scripts/seed_samples.py
uv run python scripts/seed_mixed_corpus.py

# 3. Ingest and process the full sample corpus
uv run docufoundry ingest data/samples
uv run docufoundry process --all

# 4. Run tests (unit + integration + golden failure exercises)
uv run pytest

# 5. Run real measured benchmarks (writes evaluation/reports/)
uv run python scripts/run_benchmark.py

# 6. Start the FastAPI server & interactive Evidence/Review UI
uv run docufoundry serve --host 127.0.0.1 --port 8000
# Open http://127.0.0.1:8000
```

## CLI Commands

- `docufoundry ingest <path>` — ingest file or directory with SHA-256 deduplication
- `docufoundry list` — list ingested documents and lifecycle statuses
- `docufoundry parse <doc_id>` — run baseline PyMuPDF parser & print normalized bboxes
- `docufoundry process <doc_id> | --all` — execute full routed extraction & validation pipeline
- `docufoundry worker [--once]` — drain the durable job queue
- `docufoundry serve` — launch FastAPI service + web review UI
- `docufoundry ask <doc_id> "<question>"` — grounded Q&A with evidence citations
- `docufoundry review <doc_id> approve|correct|reject` — apply human review decision
- `docufoundry analytics` — print SQL warehouse analytics summary
- `docufoundry export-feedback [path]` — export review decisions to golden JSONL

## Key API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Service liveness check |
| `POST` | `/documents` | Upload PDF/image (`?sync=true` optional) |
| `POST` | `/documents/batch` | Enqueue batch manifest paths |
| `GET` | `/documents/{id}/result` | Structured fields, line items, validation, risk score |
| `GET` | `/documents/{id}/evidence` | Normalized `[x0, y0, x1, y1]` field provenance |
| `GET` | `/documents/{id}/lineage` | Field → extraction run → SHA-256 lineage |
| `GET` | `/documents/{id}/pages/{page}/image` | Rendered PNG page image for visual review |
| `GET` | `/documents/{id}/trace` | Stage-level latency trace spans |
| `POST` | `/documents/{id}/review` | Approve, correct, or reject extracted fields |
| `POST` | `/documents/{id}/ask` | Grounded Q&A (refuses answers without citations) |
| `GET` | `/review/queue` | Open human-review queue |
| `GET` | `/analytics/summary` | Warehouse aggregations (review rates, latencies, failures) |
| `GET` | `/metrics` | Prometheus exposition metrics |

## Documentation & ADRs

- [Architecture](docs/architecture.md)
- [Data & Coordinate Schema](docs/schema.md)
- [Evaluation Methodology](docs/evaluation.md)
- [Human Review Workflow](docs/human-review.md)
- [ADR 001: Dual Storage](docs/decisions/001_storage.md)
- [ADR 002: Routed Extraction](docs/decisions/002_parser-routing.md)
- [ADR 003: Multi-Signal Risk Score](docs/decisions/003_confidence.md)

## Optional Backends (MinIO, PostgreSQL, OCR, External VLM)

- Docker Compose (`docker-compose.yml`) provides MinIO and PostgreSQL: `docker compose up -d`
- Optional extras: `uv sync --extra s3`, `uv sync --extra postgres`, `uv sync --extra ocr`
- External vision-language extraction uses env vars (`DOCUFOUNDRY_VLM_ENDPOINT_URL`, `DOCUFOUNDRY_VLM_MODEL`, `DOCUFOUNDRY_VLM_API_KEY`) with no hardcoded vendor lock-in.
