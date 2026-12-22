"""Invoice schema and layout-aware / baseline-text extractors."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from docufoundry.classification.base import DocumentType
from docufoundry.evidence.regions import FieldEvidence
from docufoundry.extraction.base import ExtractionOutput
from docufoundry.extraction.tables import extract_line_items_with_evidence
from docufoundry.parsing.base import ParsedDocument, TextBlock

_MONEY_VAL = r"(?:USD|INR|EUR|GBP|CAD|AUD|\$|€|£)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
_INV_NO_RE = re.compile(
    r"Invoice\s*(?:No\.?|Number|#)\s*:?\s*([A-Z0-9-]*\d[A-Z0-9-]*)",
    re.IGNORECASE,
)
_INV_DATE_RE = re.compile(r"Invoice\s*Date:?\s*(.+?)(?:\n|$)", re.IGNORECASE)
_DUE_DATE_RE = re.compile(r"Due\s*Date:?\s*(.+?)(?:\n|$)", re.IGNORECASE)
_CURRENCY_RE = re.compile(r"Currency:?\s*([A-Z]{3})", re.IGNORECASE)
_SUBTOTAL_RE = re.compile(rf"Subtotal:?\s*{_MONEY_VAL}", re.IGNORECASE)
_TAX_RE = re.compile(rf"Tax(?:\s*\([^)]*\))?:?\s*{_MONEY_VAL}", re.IGNORECASE)
_TOTAL_RE = re.compile(rf"(?<!Line\s)(?<!Sub)Total:?\s*{_MONEY_VAL}", re.IGNORECASE)

_NON_VENDOR_PREFIXES = (
    "invoice",
    "bill to",
    "tax id",
    "vat-",
    "gstin",
    "page ",
    "currency",
    "due date",
    "vendor tax",
)


class LineItem(BaseModel):
    description: str
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    line_total: Decimal = Field(ge=0)


class Invoice(BaseModel):
    invoice_number: str
    invoice_date: date
    due_date: date | None = None
    vendor_name: str
    currency: str
    subtotal: Decimal
    tax: Decimal
    total: Decimal
    line_items: list[LineItem] = Field(default_factory=list)


def parse_flexible_date(raw: str | None) -> str | None:
    """Normalize common invoice date strings to ISO YYYY-MM-DD."""
    if not raw:
        return None
    cleaned = raw.strip().lstrip("/").strip()
    if not cleaned or cleaned.upper() in {"N/A", "NA", "NONE", "-"}:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _clean_amount(raw: str | None) -> str | None:
    if not raw:
        return None
    return str(Decimal(raw.replace(",", "")).quantize(Decimal("0.01")))


def _infer_vendor(blocks: list[TextBlock]) -> tuple[str | None, TextBlock | None]:
    """Identify vendor name from the top-region blocks across varied invoice templates."""
    for block in blocks:
        if block.page != 1 or block.bbox[1] > 0.22:
            continue
        for raw_line in block.text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            low = line.lower()
            if any(low.startswith(prefix) for prefix in _NON_VENDOR_PREFIXES):
                continue
            if "|" in line:
                # Filter out address/tax line from modern_split template
                if re.search(r"\b(tax|vat|gstin)\b", low):
                    continue
            if re.search(r"\b\d{5}\b", line) or re.match(r"^\d+\s+[A-Za-z]", line):
                # Looks like a street address
                continue
            # Clean trailing/leading pipes or labels
            if low in {"page 1", "invoice"}:
                continue
            return line, block
    return None, None


def extract_invoice_from_layout(parsed: ParsedDocument) -> ExtractionOutput:
    """Layout-aware invoice extractor returning structured fields + normalized evidence."""
    fields: dict[str, str | None] = {
        "invoice_number": None,
        "invoice_date": None,
        "due_date": None,
        "vendor_name": None,
        "currency": None,
        "subtotal": None,
        "tax": None,
        "total": None,
    }
    evidence: list[FieldEvidence] = []
    warnings: list[str] = []
    seen_fields: set[str] = set()

    def record_field(field_name: str, value: str | None, block: TextBlock, conf: float = 0.94) -> None:
        if value is None or field_name in seen_fields:
            return
        fields[field_name] = value
        seen_fields.add(field_name)
        snippet = " / ".join(ln.strip() for ln in block.text.splitlines() if ln.strip())
        evidence.append(
            FieldEvidence(
                field=field_name,
                value=value,
                page=block.page,
                bbox=block.bbox,
                source_method="pymupdf_layout",
                confidence=conf,
                snippet=snippet,
            )
        )

    vendor, vendor_block = _infer_vendor([b for p in parsed.pages for b in p.blocks])
    if vendor and vendor_block is not None:
        record_field("vendor_name", vendor, vendor_block, conf=0.90)

    for page in parsed.pages:
        for block in page.blocks:
            flat = "\n".join(ln.strip() for ln in block.text.splitlines() if ln.strip())

            if m := _INV_NO_RE.search(flat):
                record_field("invoice_number", m.group(1).strip(), block)
            if m := _INV_DATE_RE.search(flat):
                iso = parse_flexible_date(m.group(1))
                if iso:
                    record_field("invoice_date", iso, block)
                else:
                    warnings.append(f"Unparseable invoice_date: {m.group(1)!r}")
            if m := _DUE_DATE_RE.search(flat):
                iso = parse_flexible_date(m.group(1))
                if iso:
                    record_field("due_date", iso, block)
            if m := _CURRENCY_RE.search(flat):
                record_field("currency", m.group(1).upper(), block, conf=0.96)
            if m := _SUBTOTAL_RE.search(flat):
                record_field("subtotal", _clean_amount(m.group(1)), block, conf=0.95)
            if m := _TAX_RE.search(flat):
                record_field("tax", _clean_amount(m.group(1)), block, conf=0.95)
            # Match grand total only outside subtotal/line total lines
            if "subtotal" not in flat.lower() and "line total" not in flat.lower():
                if m := _TOTAL_RE.search(flat):
                    record_field("total", _clean_amount(m.group(1)), block, conf=0.95)

    line_items, table_evidence = extract_line_items_with_evidence(parsed, source_method="pymupdf_layout")
    evidence.extend(table_evidence)

    required = ["invoice_number", "invoice_date", "vendor_name", "currency", "subtotal", "tax", "total"]
    present = sum(1 for k in required if fields.get(k) is not None)
    base_conf = round((present / len(required)) * 0.94, 4)

    return ExtractionOutput(
        document_type=DocumentType.INVOICE,
        backend_name="layout_rules",
        fields=fields,
        line_items=line_items,
        evidence=evidence,
        model_confidence=base_conf,
        estimated_cost_usd=round(0.0002 * max(parsed.page_count, 1), 6),
        warnings=warnings,
    )


def extract_invoice_simple_text(parsed: ParsedDocument) -> ExtractionOutput:
    """Deliberately simpler plain-text regex baseline (no layout, no line items, coarse page evidence)."""
    text = parsed.full_text
    fields: dict[str, str | None] = {
        "invoice_number": None,
        "invoice_date": None,
        "due_date": None,
        "vendor_name": None,
        "currency": None,
        "subtotal": None,
        "tax": None,
        "total": None,
    }
    evidence: list[FieldEvidence] = []

    if m := _INV_NO_RE.search(text):
        fields["invoice_number"] = m.group(1).strip()
    if m := _INV_DATE_RE.search(text):
        fields["invoice_date"] = parse_flexible_date(m.group(1))
    if m := _CURRENCY_RE.search(text):
        fields["currency"] = m.group(1).upper()
    if m := _SUBTOTAL_RE.search(text):
        fields["subtotal"] = _clean_amount(m.group(1))
    if m := _TAX_RE.search(text):
        fields["tax"] = _clean_amount(m.group(1))
    if m := _TOTAL_RE.search(text):
        fields["total"] = _clean_amount(m.group(1))

    # Plain-text baseline only attaches coarse full-page bboxes and misses vendor & line items
    for key, val in fields.items():
        if val is not None:
            evidence.append(
                FieldEvidence(
                    field=key,
                    value=val,
                    page=1,
                    bbox=(0.0, 0.0, 1.0, 1.0),
                    source_method="simple_text",
                    confidence=0.70,
                )
            )

    required = ["invoice_number", "invoice_date", "vendor_name", "currency", "subtotal", "tax", "total"]
    present = sum(1 for k in required if fields.get(k) is not None)
    return ExtractionOutput(
        document_type=DocumentType.INVOICE,
        backend_name="simple_text",
        fields=fields,
        line_items=[],
        evidence=evidence,
        model_confidence=round((present / len(required)) * 0.78, 4),
        estimated_cost_usd=round(0.0001 * max(parsed.page_count, 1), 6),
        warnings=["simple_text baseline does not extract vendor_name, due_date, or table line_items."],
    )
