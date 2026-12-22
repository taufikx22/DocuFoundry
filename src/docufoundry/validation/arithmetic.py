"""Deterministic arithmetic validation rules for invoices and line items (Section 17)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from docufoundry.classification.base import DocumentType
from docufoundry.validation.fields import ValidationResult


def _to_dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value).replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def validate_arithmetic(
    document_type: DocumentType,
    fields: dict[str, Any],
    line_items: list[dict[str, Any]] | None = None,
    tolerance: float = 0.02,
) -> list[ValidationResult]:
    results: list[ValidationResult] = []
    tol = Decimal(str(tolerance))

    if document_type == DocumentType.INVOICE:
        subtotal = _to_dec(fields.get("subtotal"))
        tax = _to_dec(fields.get("tax"))
        total = _to_dec(fields.get("total"))

        if subtotal is not None and tax is not None and total is not None:
            expected = subtotal + tax
            diff = abs(expected - total)
            if diff <= tol:
                results.append(
                    ValidationResult(
                        rule_name="tax_math",
                        status="PASS",
                        field_name="total",
                        message=f"subtotal ({subtotal}) + tax ({tax}) == total ({total}).",
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        rule_name="tax_math",
                        status="FAIL",
                        field_name="total",
                        message=(
                            f"Arithmetic mismatch: subtotal ({subtotal}) + tax ({tax}) = {expected}, "
                            f"but extracted total is {total} (diff={diff})."
                        ),
                    )
                )
        else:
            results.append(
                ValidationResult(
                    rule_name="tax_math",
                    status="FAIL",
                    field_name="total",
                    message="Cannot verify tax_math: subtotal, tax, or total missing.",
                )
            )

    # Line-item checks (apply whenever line items are present)
    items = line_items or []
    if items:
        item_sum = Decimal("0.00")
        all_ok = True
        for idx, item in enumerate(items):
            qty = _to_dec(item.get("quantity"))
            price = _to_dec(item.get("unit_price"))
            line_total = _to_dec(item.get("line_total"))
            if qty is None or price is None or line_total is None:
                all_ok = False
                results.append(
                    ValidationResult(
                        rule_name="line_item_math",
                        status="FAIL",
                        field_name=f"line_items[{idx}]",
                        message="Line item missing numeric quantity, unit_price, or line_total.",
                    )
                )
                continue
            expected_line = qty * price
            if abs(expected_line - line_total) > tol:
                all_ok = False
                results.append(
                    ValidationResult(
                        rule_name="line_item_math",
                        status="FAIL",
                        field_name=f"line_items[{idx}].line_total",
                        message=f"qty ({qty}) * price ({price}) = {expected_line}, got {line_total}.",
                    )
                )
            item_sum += line_total

        if all_ok:
            results.append(
                ValidationResult(
                    rule_name="line_item_math",
                    status="PASS",
                    field_name="line_items",
                    message=f"All {len(items)} line items pass qty * unit_price == line_total.",
                )
            )

        subtotal = _to_dec(fields.get("subtotal"))
        if subtotal is not None and document_type == DocumentType.INVOICE:
            diff = abs(item_sum - subtotal)
            if diff <= tol:
                results.append(
                    ValidationResult(
                        rule_name="subtotal_consistency",
                        status="PASS",
                        field_name="subtotal",
                        message=f"sum(line_items) ({item_sum}) matches subtotal ({subtotal}).",
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        rule_name="subtotal_consistency",
                        status="FAIL",
                        field_name="subtotal",
                        message=f"sum(line_items) ({item_sum}) != subtotal ({subtotal}) (diff={diff}).",
                    )
                )

    return results
