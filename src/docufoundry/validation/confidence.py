"""Transparent multi-signal confidence risk score (Section 18).

Important: This score is a weighted operational decision signal, NOT a
statistically calibrated probability.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from docufoundry.validation.fields import ValidationResult


class ConfidenceBreakdown(BaseModel):
    model_score: float = Field(ge=0.0, le=1.0)
    classifier_score: float = Field(ge=0.0, le=1.0)
    ocr_quality_score: float = Field(ge=0.0, le=1.0)
    schema_score: float = Field(ge=0.0, le=1.0)
    validation_score: float = Field(ge=0.0, le=1.0)
    evidence_score: float = Field(ge=0.0, le=1.0)
    final_score: float = Field(ge=0.0, le=1.0)
    note: str = "Weighted operational risk score (not calibrated probability)."


def compute_confidence(
    model_confidence: float,
    classifier_confidence: float,
    ocr_quality: float,
    validation_results: list[ValidationResult],
    evidence_ratio: float,
) -> ConfidenceBreakdown:
    schema_fails = [r for r in validation_results if r.rule_name == "schema_validation" and r.status == "FAIL"]
    schema_score = 0.0 if schema_fails else 1.0

    business_checks = [r for r in validation_results if r.rule_name not in {"schema_validation", "evidence_coverage"}]
    if business_checks:
        passed = sum(1 for r in business_checks if r.status == "PASS")
        validation_score = passed / len(business_checks)
    else:
        validation_score = 1.0

    weighted = (
        0.25 * model_confidence
        + 0.15 * classifier_confidence
        + 0.15 * ocr_quality
        + 0.15 * schema_score
        + 0.20 * validation_score
        + 0.10 * evidence_ratio
    )
    # Hard penalty cap when critical arithmetic or schema checks fail
    critical_fail = any(
        r.status == "FAIL" and r.rule_name in {"tax_math", "schema_validation", "evidence_mismatch"}
        for r in validation_results
    )
    final_score = min(weighted, 0.59) if critical_fail else weighted

    return ConfidenceBreakdown(
        model_score=round(model_confidence, 4),
        classifier_score=round(classifier_confidence, 4),
        ocr_quality_score=round(ocr_quality, 4),
        schema_score=round(schema_score, 4),
        validation_score=round(validation_score, 4),
        evidence_score=round(evidence_ratio, 4),
        final_score=round(max(0.0, min(1.0, final_score)), 4),
    )
