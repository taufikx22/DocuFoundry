"""Purchase order schema and layout-aware extractor."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from docufoundry.classification.base import DocumentType
from docufoundry.evidence.regions import FieldEvidence
from docufoundry.extraction.base import ExtractionOutput
from docufoundry.extraction.invoice import parse_flexible_date
from docufoundry.extraction.tables import extract_line_items_with_evidence
from docufoundry.parsing.base import ParsedDocument, TextBlock

_MONEY_VAL = r"(?:USD|INR|EUR|GBP|CAD|AUD|\$|€|£)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
_PO_NO_RE = re.compile(r"P\.?O\.?\s*No\.?:?\s*([A-Z0-9-]+)", re.IGNORECASE)
_ORDER_DATE_RE = re.compile(r"Order\s*Date:?\s*(.+?)(?:\n|$)", re.IGNORECASE)
_CURRENCY_RE = re.compile(r"Currency:?\s*([A-Z]{3})", re.IGNORECASE)
_TOTAL_RE = re.compile(rf"(?<!Line\s)(?<!Sub)Total:?\s*{_MONEY_VAL}", re.IGNORECASE)
_VENDOR_RE = re.compile(r"Vendor:?\s*(.+?)(?:\n|$)", re.IGNORECASE)


class PurchaseOrder(BaseModel):
    po_number: str
    order_date: date
    vendor_name: str
    currency: str
    total: Decimal = Field(ge=0)


def extract_purchase_order_from_layout(parsed: ParsedDocument) -> ExtractionOutput:
    fields: dict[str, str | None] = {
        "po_number": None,
        "order_date": None,
        "vendor_name": None,
        "currency": None,
        "total": None,
    }
    evidence: list[FieldEvidence] = []
    seen: set[str] = set()

    def record(name: str, value: str | None, block: TextBlock, conf: float = 0.93) -> None:
        if value is None or name in seen:
            return
        fields[name] = value
        seen.add(name)
        evidence.append(
            FieldEvidence(
                field=name,
                value=value,
                page=block.page,
                bbox=block.bbox,
                source_method="pymupdf_layout",
                confidence=conf,
                snippet=" / ".join(ln.strip() for ln in block.text.splitlines() if ln.strip()),
            )
        )

    for page in parsed.pages:
        for block in page.blocks:
            flat = "\n".join(ln.strip() for ln in block.text.splitlines() if ln.strip())
            if m := _PO_NO_RE.search(flat):
                record("po_number", m.group(1).strip(), block)
            if m := _ORDER_DATE_RE.search(flat):
                record("order_date", parse_flexible_date(m.group(1)), block)
            if m := _VENDOR_RE.search(flat):
                record("vendor_name", m.group(1).strip(), block)
            if m := _CURRENCY_RE.search(flat):
                record("currency", m.group(1).upper(), block, conf=0.95)
            if "line total" not in flat.lower():
                if m := _TOTAL_RE.search(flat):
                    val = str(Decimal(m.group(1).replace(",", "")).quantize(Decimal("0.01")))
                    record("total", val, block, conf=0.95)

    line_items, table_ev = extract_line_items_with_evidence(parsed)
    evidence.extend(table_ev)
    present = sum(1 for v in fields.values() if v is not None)
    return ExtractionOutput(
        document_type=DocumentType.PURCHASE_ORDER,
        backend_name="layout_rules",
        fields=fields,
        line_items=line_items,
        evidence=evidence,
        model_confidence=round((present / len(fields)) * 0.93, 4),
        estimated_cost_usd=round(0.0002 * max(parsed.page_count, 1), 6),
    )
