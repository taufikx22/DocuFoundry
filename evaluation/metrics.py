"""Automated evaluation metrics (Sections 27, 28, 48, 49)."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any


def normalize_value(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    try:
        d = Decimal(s.replace(",", ""))
        return f"{d:.2f}"
    except (InvalidOperation, ValueError):
        return s.lower()


def compute_classification_metrics(
    truth_labels: list[str], pred_labels: list[str]
) -> dict[str, Any]:
    assert len(truth_labels) == len(pred_labels)
    total = len(truth_labels)
    correct = sum(1 for t, p in zip(truth_labels, pred_labels) if t == p)
    classes = sorted(set(truth_labels) | set(pred_labels))

    per_class_f1: dict[str, float] = {}
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for t, p in zip(truth_labels, pred_labels):
        confusion[t][p] += 1

    for c in classes:
        tp = confusion[c][c]
        fp = sum(confusion[t][c] for t in classes if t != c)
        fn = sum(confusion[c][p] for p in classes if p != c)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        per_class_f1[c] = round((2 * prec * rec) / (prec + rec), 4) if (prec + rec) else 0.0

    macro_f1 = round(sum(per_class_f1.values()) / len(per_class_f1), 4) if per_class_f1 else 0.0
    return {
        "accuracy": round(correct / total, 4) if total else 0.0,
        "macro_f1": macro_f1,
        "per_class_f1": per_class_f1,
        "confusion_matrix": {t: dict(row) for t, row in confusion.items()},
    }


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = math.ceil((pct / 100.0) * len(ordered)) - 1
    return round(ordered[max(0, min(len(ordered) - 1, idx))], 2)


def evaluate_extraction_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute field match, table accuracy, auto-approval precision, review rate, latency, and cost.

    Each record contains:
      - truth_type, pred_type
      - truth_fields, pred_fields
      - truth_line_count, pred_line_count
      - status ("APPROVED" | "REVIEW_REQUIRED" | "FAILED")
      - evidence_count, expected_evidence_count
      - duration_ms, estimated_cost_usd
      - is_valid_ground_truth (bool: False for deliberate arithmetic mismatch fixtures)
    """
    field_hits: Counter[str] = Counter()
    field_totals: Counter[str] = Counter()

    auto_approved_total = 0
    auto_approved_correct = 0
    review_required = 0
    table_exact = 0
    table_docs = 0
    evidence_supported = 0
    evidence_expected = 0
    latencies: list[float] = []
    costs: list[float] = []

    truth_types = [r["truth_type"] for r in records]
    pred_types = [r["pred_type"] for r in records]

    for r in records:
        latencies.append(float(r.get("duration_ms", 0.0)))
        costs.append(float(r.get("estimated_cost_usd", 0.0)))
        evidence_supported += int(r.get("evidence_count", 0))
        evidence_expected += int(r.get("expected_evidence_count", 0))

        truth_fields: dict[str, Any] = r["truth_fields"]
        pred_fields: dict[str, Any] = r["pred_fields"]
        doc_all_correct = bool(r.get("is_valid_ground_truth", True))

        for key, tval in truth_fields.items():
            if tval is None:
                continue
            field_totals[key] += 1
            if normalize_value(pred_fields.get(key)) == normalize_value(tval):
                field_hits[key] += 1
            else:
                doc_all_correct = False

        if r.get("truth_line_count", 0) > 0:
            table_docs += 1
            if r.get("pred_line_count", 0) == r["truth_line_count"]:
                table_exact += 1

        if r["status"] == "APPROVED":
            auto_approved_total += 1
            if doc_all_correct:
                auto_approved_correct += 1
        elif r["status"] == "REVIEW_REQUIRED":
            review_required += 1

    total_docs = len(records)
    overall_field_hits = sum(field_hits.values())
    overall_field_total = sum(field_totals.values())
    per_field = {
        k: round(field_hits[k] / field_totals[k], 4)
        for k in sorted(field_totals.keys())
    }

    return {
        "documents_evaluated": total_docs,
        "classification": compute_classification_metrics(truth_types, pred_types),
        "field_accuracy_overall": round(overall_field_hits / overall_field_total, 4)
        if overall_field_total
        else 0.0,
        "field_accuracy_by_field": per_field,
        "line_item_count_accuracy": round(table_exact / table_docs, 4) if table_docs else 0.0,
        "evidence_coverage_rate": round(min(1.0, evidence_supported / evidence_expected), 4)
        if evidence_expected
        else 0.0,
        "automation_rate": round(auto_approved_total / total_docs, 4) if total_docs else 0.0,
        "review_rate": round(review_required / total_docs, 4) if total_docs else 0.0,
        "auto_approval_precision": round(auto_approved_correct / auto_approved_total, 4)
        if auto_approved_total
        else 0.0,
        "p50_latency_ms": percentile(latencies, 50),
        "p95_latency_ms": percentile(latencies, 95),
        "avg_cost_per_doc_usd": round(sum(costs) / total_docs, 6) if total_docs else 0.0,
    }
