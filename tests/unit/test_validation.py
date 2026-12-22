"""Unit tests for deterministic validation rules and confidence scoring."""

from __future__ import annotations

from docufoundry.classification.base import DocumentType
from docufoundry.validation.arithmetic import validate_arithmetic
from docufoundry.validation.confidence import compute_confidence
from docufoundry.validation.fields import validate_fields
from docufoundry.validation.schema import validate_schema


def _valid_invoice_fields() -> dict[str, str]:
    return {
        "invoice_number": "INV-100",
        "invoice_date": "2026-08-01",
        "due_date": "2026-08-31",
        "vendor_name": "Acme Corp",
        "currency": "USD",
        "subtotal": "1000.00",
        "tax": "80.00",
        "total": "1080.00",
    }


def test_arithmetic_passes_for_valid_invoice_and_lines() -> None:
    items = [
        {"description": "Widget A", "quantity": 2, "unit_price": "250.00", "line_total": "500.00"},
        {"description": "Widget B", "quantity": 5, "unit_price": "100.00", "line_total": "500.00"},
    ]
    results = validate_arithmetic(DocumentType.INVOICE, _valid_invoice_fields(), line_items=items)
    assert all(r.status == "PASS" for r in results)


def test_arithmetic_catches_total_and_line_mismatch() -> None:
    fields = _valid_invoice_fields()
    fields["total"] = "1200.00"
    items = [{"description": "Widget A", "quantity": 2, "unit_price": "250.00", "line_total": "600.00"}]
    results = validate_arithmetic(DocumentType.INVOICE, fields, line_items=items)
    failed_rules = {r.rule_name for r in results if r.status == "FAIL"}
    assert "tax_math" in failed_rules
    assert "line_item_math" in failed_rules
    assert "subtotal_consistency" in failed_rules


def test_date_order_and_currency_validation() -> None:
    fields = _valid_invoice_fields()
    fields["due_date"] = "2026-07-01"
    fields["currency"] = "XYZ"
    results = validate_fields(DocumentType.INVOICE, fields)
    failed = {(r.rule_name, r.field_name) for r in results if r.status == "FAIL"}
    assert ("date_order", "due_date") in failed
    assert ("currency_supported", "currency") in failed


def test_schema_validation_gate() -> None:
    good = validate_schema(DocumentType.INVOICE, _valid_invoice_fields(), [])
    assert good.status == "PASS"
    bad_fields = _valid_invoice_fields()
    bad_fields["total"] = "not-a-number"
    bad = validate_schema(DocumentType.INVOICE, bad_fields, [])
    assert bad.status == "FAIL"


def test_confidence_capped_on_critical_failure() -> None:
    fields = _valid_invoice_fields()
    fields["total"] = "9999.00"
    results = validate_arithmetic(DocumentType.INVOICE, fields)
    breakdown = compute_confidence(
        model_confidence=0.99,
        classifier_confidence=0.99,
        ocr_quality=0.99,
        validation_results=results,
        evidence_ratio=1.0,
    )
    assert breakdown.final_score <= 0.59
