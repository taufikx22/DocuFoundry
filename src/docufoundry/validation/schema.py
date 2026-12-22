"""Strict Pydantic schema validation gate (Section 15)."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from docufoundry.classification.base import DocumentType
from docufoundry.validation.fields import ValidationResult


def validate_schema(
    document_type: DocumentType,
    fields: dict[str, Any],
    line_items: list[dict[str, Any]] | None = None,
) -> ValidationResult:
    """Validate extracted dictionary against the strict target Pydantic schema."""
    from docufoundry.extraction.invoice import Invoice
    from docufoundry.extraction.purchase_order import PurchaseOrder
    from docufoundry.extraction.receipt import Receipt

    payload = dict(fields)
    if document_type == DocumentType.INVOICE:
        payload["line_items"] = line_items or []
        model_cls = Invoice
    elif document_type == DocumentType.PURCHASE_ORDER:
        model_cls = PurchaseOrder
    elif document_type == DocumentType.RECEIPT:
        model_cls = Receipt
    else:
        return ValidationResult(
            rule_name="schema_validation",
            status="FAIL",
            field_name="document_type",
            message=f"No target schema defined for document_type={document_type.value!r}",
        )

    try:
        model_cls.model_validate(payload)
        return ValidationResult(
            rule_name="schema_validation",
            status="PASS",
            field_name="schema",
            message=f"Valid {model_cls.__name__} schema.",
        )
    except ValidationError as exc:
        err_fields = ", ".join(str(e["loc"][0]) for e in exc.errors() if e.get("loc"))
        return ValidationResult(
            rule_name="schema_validation",
            status="FAIL",
            field_name=err_fields or "schema",
            message=f"{model_cls.__name__} schema validation failed: {exc.error_count()} error(s) ({err_fields})",
        )
