# ADR 002: Routed Extraction Over Single-Model-For-Everything

## Context
Sending every digital PDF page to a multimodal vision model increases latency and cost without adding accuracy over deterministic parsing when selectable text and geometry are already intact.

## Decision
Parse with PyMuPDF first and evaluate per-page embedded text density (`min_chars_for_digital_page`). Route digital pages to `layout_rules` (preserving normalized bounding boxes). Route low-text/scanned pages to `ocr_fallback` (when Tesseract is installed), `multimodal_vlm` (when configured), or `scanned_review_only` → human review.

## Consequences
- Fast, low-cost execution on digital enterprise invoices.
- Explicit safety net for poor/image-only scans instead of silently accepting empty output.
