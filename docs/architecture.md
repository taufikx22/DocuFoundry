# DocuFoundry Architecture

```text
Client / API / CLI / Batch
          |
          v
  +---------------+     +-------------------+
  | Ingestion     |---->| Object Storage    | (LocalObjectStore / S3-MinIO)
  | SHA-256 dedupe|     | raw + layout JSON |
  +-------+-------+     +-------------------+
          |
          v
  +---------------+
  | Durable Queue | (SQLite jobs table; idempotent by document_id + pipeline_version)
  +-------+-------+
          |
          v
  +---------------+     +-------------------+
  | Parse & Route |---->| OCR / VLM route   | (when page char_count < threshold)
  +-------+-------+     +-------------------+
          |
          v
  +---------------+
  | Classify      | (invoice / purchase_order / receipt / unknown)
  +-------+-------+
          |
          v
  +---------------+
  | Extract       | (ExtractorBackend protocol: layout_rules / simple_text / external_vlm)
  +-------+-------+
          |
          v
  +---------------+
  | Validate      | (Pydantic schema + dates/currencies + arithmetic + evidence overlap)
  +-------+-------+
          |
     +----+----+
     |         |
     v         v
 APPROVED   REVIEW_REQUIRED --> Human Review UI --> Correction Feedback JSONL
     |         |
     +----+----+
          v
  Warehouse Tables (invoice_headers, invoice_line_items, field_evidence, trace_spans)
          |
     +----+----+
     |         |
     v         v
  Analytics  Grounded Q&A (refuses answers without region citations)
```

## Key Engineering Choices

- **Normalized bounding boxes (`[0, 1]`)** decouple evidence storage from DPI and viewport sizes.
- **Retryability contract** separates transient provider failures (`MODEL_TIMEOUT`, HTTP 429/5xx) from deterministic document errors (`CORRUPT_PDF`, `UNSUPPORTED_DOCUMENT`).
- **Idempotency** is enforced via unique `sha256` on `documents`, unique `(document_id, pipeline_version, stage)` on `processing_runs`, and unique `(document_id, pipeline_version)` on `extractions` and `jobs`.
- **Observability** records stage-level `trace_spans`, structured PII-safe JSON logs, and Prometheus metrics at `/metrics`.
