"""Rule-based multi-signal document classifier (Section 13)."""

from __future__ import annotations

import re

from docufoundry.classification.base import ClassificationResult, DocumentType
from docufoundry.parsing.base import ParsedDocument

_PATTERNS: dict[DocumentType, list[tuple[str, re.Pattern[str], float]]] = {
    DocumentType.INVOICE: [
        ("header_invoice", re.compile(r"\binvoice\b", re.IGNORECASE), 0.35),
        ("invoice_number", re.compile(r"\binvoice\s*(?:no\.?|number|#)\b", re.IGNORECASE), 0.30),
        ("bill_to", re.compile(r"\bbill\s+to\b", re.IGNORECASE), 0.15),
        ("due_date", re.compile(r"\bdue\s+date\b", re.IGNORECASE), 0.12),
        ("subtotal_tax", re.compile(r"\bsubtotal\b.*\btax\b", re.IGNORECASE | re.DOTALL), 0.15),
    ],
    DocumentType.PURCHASE_ORDER: [
        ("header_po", re.compile(r"\bpurchase\s+order\b", re.IGNORECASE), 0.45),
        ("po_number", re.compile(r"\bp\.?o\.?\s*(?:no\.?|number|#)\b", re.IGNORECASE), 0.30),
        ("ship_to", re.compile(r"\bship\s+to\b", re.IGNORECASE), 0.15),
        ("order_date", re.compile(r"\border\s+date\b", re.IGNORECASE), 0.15),
    ],
    DocumentType.RECEIPT: [
        ("header_receipt", re.compile(r"\breceipt\b", re.IGNORECASE), 0.40),
        ("receipt_no", re.compile(r"\breceipt\s*(?:no\.?|number|#)\b", re.IGNORECASE), 0.25),
        ("payment_method", re.compile(r"\b(?:paid|payment\s+method|card\s+ending|cash)\b", re.IGNORECASE), 0.20),
        ("thank_you", re.compile(r"\bthank\s+you\s+for\s+your\s+purchase\b", re.IGNORECASE), 0.15),
    ],
}


def classify_document(parsed: ParsedDocument) -> ClassificationResult:
    """Classify a parsed document into invoice, purchase_order, receipt, or unknown."""
    text = parsed.full_text
    if not text.strip():
        return ClassificationResult(
            document_type=DocumentType.UNKNOWN,
            confidence=0.0,
            matched_signals=["empty_text"],
        )

    scores: dict[DocumentType, float] = {}
    signals: dict[DocumentType, list[str]] = {}
    for doc_type, rules in _PATTERNS.items():
        score = 0.0
        matched: list[str] = []
        for name, pattern, weight in rules:
            if pattern.search(text):
                score += weight
                matched.append(name)
        scores[doc_type] = min(score, 0.99)
        signals[doc_type] = matched

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best_type, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0

    # Reduce confidence if competing classes are close
    margin_penalty = 0.0
    if second_score > 0 and (best_score - second_score) < 0.25:
        margin_penalty = 0.20

    final_confidence = round(max(0.0, min(0.99, best_score - margin_penalty)), 4)
    if best_score < 0.35:
        return ClassificationResult(
            document_type=DocumentType.UNKNOWN,
            confidence=round(best_score, 4),
            matched_signals=signals[best_type],
        )

    return ClassificationResult(
        document_type=best_type,
        confidence=final_confidence,
        matched_signals=signals[best_type],
    )
