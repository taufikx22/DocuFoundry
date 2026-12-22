"""Review routing trigger rules (Section 19)."""

from __future__ import annotations

from docufoundry.config import RoutingConfig
from docufoundry.validation.confidence import ConfidenceBreakdown
from docufoundry.validation.fields import ValidationResult


def evaluate_review_triggers(
    classifier_confidence: float,
    confidence: ConfidenceBreakdown,
    validation_results: list[ValidationResult],
    has_likely_scanned_page: bool,
    config: RoutingConfig | None = None,
) -> list[str]:
    """Return explicit human-readable reasons why a document requires review."""
    cfg = config or RoutingConfig()
    reasons: list[str] = []

    if classifier_confidence < cfg.classifier_confidence_threshold:
        reasons.append(
            f"LOW_CLASSIFIER_CONFIDENCE ({classifier_confidence:.2f} < {cfg.classifier_confidence_threshold:.2f})"
        )
    if confidence.final_score < cfg.overall_confidence_threshold:
        reasons.append(
            f"LOW_CONFIDENCE ({confidence.final_score:.2f} < {cfg.overall_confidence_threshold:.2f})"
        )
    if has_likely_scanned_page:
        reasons.append("OCR_REQUIRED_OR_POOR_SCAN")

    for vr in validation_results:
        if vr.status == "FAIL":
            reasons.append(f"VALIDATION_FAIL:{vr.rule_name}:{vr.field_name or ''}")

    return reasons
