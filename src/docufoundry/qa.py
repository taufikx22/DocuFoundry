"""Grounded document Q&A refusing to answer without evidence citations (Section 29)."""

from __future__ import annotations

import re

from docufoundry.evidence.citations import Citation, GroundedAnswer
from docufoundry.storage.metadata_store import MetadataStore

_FIELD_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("total", ("grand total", "total amount", "amount due", "total")),
    ("subtotal", ("subtotal", "sub-total", "sub total")),
    ("tax", ("tax", "gst", "vat")),
    ("invoice_number", ("invoice number", "invoice no", "inv number", "inv no")),
    ("invoice_date", ("invoice date", "dated", "issue date", "date")),
    ("due_date", ("due date", "payment due", "due")),
    ("vendor_name", ("vendor", "supplier", "seller", "billed by", "from")),
    ("currency", ("currency",)),
    ("po_number", ("po number", "purchase order number", "po no")),
    ("receipt_number", ("receipt number", "receipt no")),
]


def answer_question(
    document_id: str,
    question: str,
    metadata_store: MetadataStore,
) -> GroundedAnswer:
    """Answer a question strictly from extracted fields backed by stored region evidence."""
    result = metadata_store.get_latest_result(document_id)
    if result is None:
        return GroundedAnswer(
            question=question,
            grounded=False,
            confidence=0.0,
            reason="Document has not been extracted yet.",
        )

    q_low = question.lower().strip()
    fields: dict[str, str | None] = result["fields"]
    ev_by_field = {ev["field"]: ev for ev in result["evidence"]}

    # 1. Direct structured field matching
    for field_name, keywords in _FIELD_KEYWORDS:
        if any(kw in q_low for kw in keywords):
            val = fields.get(field_name)
            ev = ev_by_field.get(field_name)
            if val is None:
                continue
            if ev is None:
                return GroundedAnswer(
                    question=question,
                    grounded=False,
                    confidence=0.0,
                    reason=f"Field '{field_name}' exists but lacks region evidence; refusing ungrounded answer.",
                )
            currency = fields.get("currency")
            display = f"{currency} {val}" if (currency and field_name in {"total", "subtotal", "tax"}) else str(val)
            return GroundedAnswer(
                question=question,
                answer=display,
                grounded=True,
                confidence=float(ev["confidence"]),
                citations=[
                    Citation(
                        document_id=document_id,
                        field=field_name,
                        page=int(ev["page"]),
                        bbox=tuple(ev["bbox"]),
                        snippet=ev.get("snippet") or str(val),
                    )
                ],
            )

    # 2. Fallback keyword search over evidenced snippets
    tokens = {t for t in re.findall(r"[a-z0-9]{3,}", q_low) if t not in {"what", "was", "the", "this", "for", "does", "show"}}
    if tokens:
        best_ev = None
        best_overlap = 0
        for ev in result["evidence"]:
            hay = f"{ev['field']} {ev.get('snippet') or ''} {ev['value']}".lower()
            overlap = sum(1 for tok in tokens if tok in hay)
            if overlap > best_overlap:
                best_overlap = overlap
                best_ev = ev
        if best_ev is not None and best_overlap >= 1:
            return GroundedAnswer(
                question=question,
                answer=str(best_ev["value"]),
                grounded=True,
                confidence=round(float(best_ev["confidence"]) * 0.85, 4),
                citations=[
                    Citation(
                        document_id=document_id,
                        field=best_ev["field"],
                        page=int(best_ev["page"]),
                        bbox=tuple(best_ev["bbox"]),
                        snippet=best_ev.get("snippet") or str(best_ev["value"]),
                    )
                ],
            )

    return GroundedAnswer(
        question=question,
        grounded=False,
        confidence=0.0,
        reason="No matching evidence found in document.",
    )
