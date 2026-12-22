"""Deterministic field, date, currency, and evidence-grounding validation rules."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel

from docufoundry.classification.base import DocumentType
from docufoundry.evidence.regions import FieldEvidence, verify_evidence_matches_text
from docufoundry.parsing.base import ParsedDocument

SUPPORTED_CURRENCIES = {"USD", "INR", "EUR", "GBP", "CAD", "AUD"}

REQUIRED_BY_TYPE: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.INVOICE: ("invoice_number", "invoice_date", "vendor_name", "currency", "subtotal", "tax", "total"),
    DocumentType.PURCHASE_ORDER: ("po_number", "order_date", "vendor_name", "currency", "total"),
    DocumentType.RECEIPT: ("receipt_number", "receipt_date", "merchant_name", "currency", "total"),
}


class ValidationResult(BaseModel):
    rule_name: str
    status: str  # "PASS", "FAIL", "WARN"
    field_name: str | None = None
    message: str


def validate_fields(
    document_type: DocumentType,
    fields: dict[str, Any],
    evidence: list[FieldEvidence] | None = None,
    parsed: ParsedDocument | None = None,
    supported_currencies: set[str] | None = None,
) -> list[ValidationResult]:
    results: list[ValidationResult] = []
    currencies = supported_currencies or SUPPORTED_CURRENCIES

    # 1. Required fields
    required = REQUIRED_BY_TYPE.get(document_type, ())
    for key in required:
        val = fields.get(key)
        if val is None or str(val).strip() == "":
            results.append(
                ValidationResult(
                    rule_name="required_fields",
                    status="FAIL",
                    field_name=key,
                    message=f"Required field '{key}' is missing.",
                )
            )
        else:
            results.append(
                ValidationResult(
                    rule_name="required_fields",
                    status="PASS",
                    field_name=key,
                    message=f"Required field '{key}' present.",
                )
            )

    # 2. Currency check
    currency = fields.get("currency")
    if currency is not None:
        if str(currency).upper() in currencies:
            results.append(
                ValidationResult(
                    rule_name="currency_supported",
                    status="PASS",
                    field_name="currency",
                    message=f"Currency '{currency}' is supported.",
                )
            )
        else:
            results.append(
                ValidationResult(
                    rule_name="currency_supported",
                    status="FAIL",
                    field_name="currency",
                    message=f"Unsupported currency '{currency}'.",
                )
            )

    # 3. Date validity & ordering
    inv_date_raw = fields.get("invoice_date") or fields.get("order_date") or fields.get("receipt_date")
    due_date_raw = fields.get("due_date")
    if inv_date_raw:
        try:
            inv_dt = date.fromisoformat(str(inv_date_raw))
            if due_date_raw:
                due_dt = date.fromisoformat(str(due_date_raw))
                if due_dt < inv_dt:
                    results.append(
                        ValidationResult(
                            rule_name="date_order",
                            status="FAIL",
                            field_name="due_date",
                            message=f"due_date ({due_dt}) precedes invoice_date ({inv_dt}).",
                        )
                    )
                else:
                    results.append(
                        ValidationResult(
                            rule_name="date_order",
                            status="PASS",
                            field_name="due_date",
                            message="due_date is on or after invoice_date.",
                        )
                    )
            elif document_type == DocumentType.INVOICE:
                results.append(
                    ValidationResult(
                        rule_name="date_order",
                        status="WARN",
                        field_name="due_date",
                        message="Optional field 'due_date' is missing.",
                    )
                )
        except ValueError:
            results.append(
                ValidationResult(
                    rule_name="date_format",
                    status="FAIL",
                    field_name="invoice_date",
                    message=f"Invalid ISO date '{inv_date_raw}'.",
                )
            )

    # 4. Evidence coverage & mismatch check (Section 16 / Exercise 7)
    if evidence is not None and parsed is not None:
        ev_by_field = {ev.field: ev for ev in evidence}
        for key in required:
            if fields.get(key) is None:
                continue
            ev = ev_by_field.get(key)
            if ev is None:
                results.append(
                    ValidationResult(
                        rule_name="evidence_coverage",
                        status="WARN",
                        field_name=key,
                        message=f"No region evidence attached for '{key}'.",
                    )
                )
            elif not verify_evidence_matches_text(ev, parsed):
                results.append(
                    ValidationResult(
                        rule_name="evidence_mismatch",
                        status="FAIL",
                        field_name=key,
                        message=f"Cited evidence region on page {ev.page} does not contain value '{ev.value}'.",
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        rule_name="evidence_coverage",
                        status="PASS",
                        field_name=key,
                        message=f"Evidence verified on page {ev.page}.",
                    )
                )

    return results
