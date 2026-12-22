"""Structured table-row extraction from normalized text blocks."""

from __future__ import annotations

import re
from decimal import Decimal

from docufoundry.evidence.regions import FieldEvidence
from docufoundry.parsing.base import ParsedDocument

_MONEY_NUM = r"(?:USD|INR|EUR|GBP|CAD|AUD|\$|€|£)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
_LINE_ITEM_RE = re.compile(
    rf"^(?P<desc>.+?)\s+(?P<qty>\d+)\s+{_MONEY_NUM}\s+{_MONEY_NUM}$",
    re.IGNORECASE,
)


def _to_decimal_str(raw: str) -> str:
    return str(Decimal(raw.replace(",", "")).quantize(Decimal("0.01")))


def extract_line_items_with_evidence(
    parsed: ParsedDocument,
    source_method: str = "pymupdf_layout",
) -> tuple[list[dict[str, str | int]], list[FieldEvidence]]:
    """Extract table line items across single or multiple pages with row bboxes."""
    items: list[dict[str, str | int]] = []
    evidence: list[FieldEvidence] = []
    in_table = False

    for page in parsed.pages:
        for block in page.blocks:
            flat = " ".join(line.strip() for line in block.text.splitlines() if line.strip())
            lower = flat.lower()

            if "description" in lower and ("qty" in lower or "quantity" in lower) and "total" in lower:
                in_table = True
                continue

            if in_table and (
                lower.startswith("subtotal")
                or lower.startswith("total:")
                or lower.startswith("notes:")
                or lower.startswith("continued on page")
            ):
                if lower.startswith("continued on page"):
                    # Keep in_table active across page breaks
                    continue
                in_table = False
                continue

            if not in_table:
                continue

            match = _LINE_ITEM_RE.match(flat)
            if not match:
                continue

            desc = match.group("desc").strip()
            qty = int(match.group("qty"))
            unit_price = _to_decimal_str(match.group(3))
            line_total = _to_decimal_str(match.group(4))
            idx = len(items)
            items.append(
                {
                    "description": desc,
                    "quantity": qty,
                    "unit_price": unit_price,
                    "line_total": line_total,
                }
            )
            evidence.append(
                FieldEvidence(
                    field=f"line_items[{idx}].line_total",
                    value=line_total,
                    page=page.page_number,
                    bbox=block.bbox,
                    source_method=source_method,
                    confidence=0.92,
                    snippet=flat,
                )
            )
            evidence.append(
                FieldEvidence(
                    field=f"line_items[{idx}].description",
                    value=desc,
                    page=page.page_number,
                    bbox=block.bbox,
                    source_method=source_method,
                    confidence=0.92,
                    snippet=flat,
                )
            )

    return items, evidence
