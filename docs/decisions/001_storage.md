# ADR 001: Dual Storage (Object Store + Relational Metadata)

## Context
Document pipelines handle two very different data profiles:
1. Immutable large binaries (original PDFs, rendered PNGs, full layout JSON).
2. Queryable transactional/analytical records (status, dedupe hashes, fields, validation checks, review tasks, line items).

## Decision
Use an `ObjectStore` protocol (`LocalObjectStore` for zero-dependency dev, `S3ObjectStore` for MinIO/S3) alongside a relational metadata/warehouse store (SQLite locally with matching PostgreSQL DDL in `src/docufoundry/storage/postgres.py`).

## Consequences
- No binary blobs bloat database tables.
- Switching local dev to MinIO requires only a config/env change (`DOCUFOUNDRY_STORAGE_BACKEND=s3`).
