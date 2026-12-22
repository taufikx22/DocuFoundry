# Human Review Workflow

A document is routed to `REVIEW_REQUIRED` when any of the following hold:
1. Classifier confidence is below threshold (`0.85` local default).
2. Overall risk score is below threshold (`0.85` local default).
3. Any page has low embedded text (`is_likely_scanned=True`) without OCR fallback.
4. Any deterministic validation rule fails (schema, required field, currency, date order, `tax_math`, `line_item_math`, `subtotal_consistency`, or `evidence_mismatch`).

Reviewers can inspect documents in the web UI (`uv run docufoundry serve` → `http://127.0.0.1:8000`) or via CLI:

```powershell
uv run docufoundry review <document_id> correct --corrections '{"total": "1475.00"}' --reason "Fixed OCR digit"
uv run docufoundry export-feedback evaluation/feedback.jsonl
```

Every decision persists the original fields, corrections, reviewer identity, reason, and pipeline version so corrections become evaluation feedback.
