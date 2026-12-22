# DocuFoundry Data & Coordinate Schema

## 1. Normalized Bounding Boxes

All layout elements returned by parsers use **normalized page coordinates** in `[0.0, 1.0]` with origin at the **top-left** of the page:

```text
bbox = [x0, y0, x1, y1]
```

- `0.0 <= x0 <= x1 <= 1.0`
- `0.0 <= y0 <= y1 <= 1.0`
- Derived by dividing PyMuPDF point coordinates by `(page_width, page_height)` and clamping to `[0.0, 1.0]`.

Why normalized coordinates?
- Resolution-independent across rendered PNG DPIs, review UI viewports, and different parsers.
- Matches the evidence contract described in Sections 3, 14, and 16 of the specification.

## 2. Document Lifecycle Statuses

```text
RECEIVED -> PREPROCESSING -> CLASSIFIED -> PARSED -> EXTRACTED -> VALIDATING
         -> REVIEW_REQUIRED | APPROVED
         -> FAILED (with structured error category + retryable flag)
```

Current M0–M2 implementation transitions documents through:
- `RECEIVED` (ingested, checksummed, stored in object store + metadata DB)
- `PARSED` (PyMuPDF layout JSON written to object store + page counts recorded)
- `FAILED` (on invalid/corrupt input)

## 3. Target Invoice Schema (for M3 Implementation)

```python
from datetime import date
from decimal import Decimal
from pydantic import BaseModel

class LineItem(BaseModel):
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal

class Invoice(BaseModel):
    invoice_number: str
    invoice_date: date
    due_date: date | None = None
    vendor_name: str
    currency: str
    subtotal: Decimal
    tax: Decimal
    total: Decimal
    line_items: list[LineItem]
```

## 4. Field Evidence Contract (for M5 Implementation)

```json
{
  "field": "total",
  "value": "147500.00",
  "page": 1,
  "bbox": [0.71, 0.82, 0.95, 0.91],
  "source_method": "pymupdf",
  "confidence": 0.95
}
```
