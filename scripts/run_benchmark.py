"""Run real measured benchmarks comparing pipeline backends against the labelled corpus.

Outputs:
  - evaluation/reports/benchmark_results.json
  - evaluation/reports/benchmark_report.md
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from docufoundry.config import AppConfig, MetadataConfig, StorageConfig
from docufoundry.extraction.providers import build_extractor
from docufoundry.ingestion.uploader import ingest_document
from docufoundry.orchestration.jobs import process_document
from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import LocalObjectStore
from evaluation.metrics import evaluate_extraction_records


def _load_invoice_corpus() -> list[tuple[Path, dict[str, Any]]]:
    samples_dir = REPO_ROOT / "data" / "samples"
    gt_path = REPO_ROOT / "data" / "manifests" / "ground_truth.jsonl"
    items: list[tuple[Path, dict[str, Any]]] = []
    for line in gt_path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        # Skip exact duplicate copy for extraction accuracy scoring
        if row.get("edge_case") == "exact_duplicate_of_001":
            continue
        pdf_path = samples_dir / row["filename"]
        if pdf_path.exists():
            items.append((pdf_path, row))
    return items


def _load_mixed_corpus() -> list[tuple[Path, dict[str, Any]]]:
    corpus_dir = REPO_ROOT / "evaluation" / "datasets" / "mixed_corpus"
    gt_path = REPO_ROOT / "evaluation" / "annotations" / "mixed_ground_truth.jsonl"
    if not gt_path.exists():
        return []
    items: list[tuple[Path, dict[str, Any]]] = []
    for line in gt_path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        pdf_path = corpus_dir / row["filename"]
        if pdf_path.exists():
            items.append((pdf_path, row))
    return items


def run_backend(backend_name: str, corpus: list[tuple[Path, dict[str, Any]]]) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        cfg = AppConfig(
            pipeline_version=f"bench-{backend_name}",
            storage=StorageConfig(backend="local", local_dir=tmp_path / "obj"),
            metadata=MetadataConfig(db_path=tmp_path / "meta.db"),
        )
        obj_store = LocalObjectStore(cfg.storage.local_dir)
        meta_store = MetadataStore(cfg.metadata.db_path)
        backend = build_extractor(backend_name, cfg.extraction)

        for pdf_path, gt in corpus:
            ing = ingest_document(pdf_path, obj_store, meta_store, config=cfg.ingestion)
            t0 = time.perf_counter()
            outcome = process_document(
                ing.document.document_id,
                obj_store,
                meta_store,
                cfg,
                extractor_override=backend,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000

            doc_type = gt["document_type"]
            if doc_type == "invoice":
                truth_fields = {
                    "invoice_number": gt["invoice_number"],
                    "invoice_date": gt["invoice_date"],
                    "vendor_name": gt["vendor_name"],
                    "currency": gt["currency"],
                    "subtotal": gt["subtotal"],
                    "tax": gt["tax"],
                    "total": gt["total"],
                }
                expected_ev = len(truth_fields)
            else:
                truth_fields = gt.get("fields", {})
                expected_ev = len(truth_fields)

            records.append(
                {
                    "filename": pdf_path.name,
                    "truth_type": doc_type,
                    "pred_type": outcome.document_type,
                    "truth_fields": truth_fields,
                    "pred_fields": outcome.fields,
                    "truth_line_count": len(gt.get("line_items", [])),
                    "pred_line_count": len(outcome.line_items),
                    "status": outcome.status.value,
                    "evidence_count": sum(
                        1
                        for ev in meta_store.get_latest_result(ing.document.document_id)["evidence"]
                        if ev["field"] in truth_fields
                    ),
                    "expected_evidence_count": expected_ev,
                    "duration_ms": elapsed_ms,
                    "estimated_cost_usd": outcome.estimated_cost_usd,
                    "is_valid_ground_truth": gt.get("edge_case") not in {"arithmetic_mismatch", "no_embedded_text_scan"},
                }
            )

    return evaluate_extraction_records(records)


def main() -> None:
    corpus = _load_invoice_corpus() + _load_mixed_corpus()
    if not corpus:
        raise RuntimeError("No corpus files found. Run scripts/seed_samples.py first.")

    backends = ["simple_text", "layout_rules"]
    summary = {name: run_backend(name, corpus) for name in backends}

    reports_dir = REPO_ROOT / "evaluation" / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    json_path = reports_dir / "benchmark_results.json"
    json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    lines = [
        "# DocuFoundry Benchmark Report",
        "",
        f"Measured on **{len(corpus)} synthetic documents** (invoices, purchase orders, receipts, and edge cases).",
        "All numbers below were produced directly by running `scripts/run_benchmark.py`.",
        "",
        "| Backend | Class Acc | Macro F1 | Field Acc | Line-Item Acc | Auto-Approval Prec | Review Rate | p50 ms | p95 ms | Est. Cost/Doc |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in backends:
        m = summary[name]
        c = m["classification"]
        lines.append(
            f"| `{name}` | {c['accuracy']:.3f} | {c['macro_f1']:.3f} | {m['field_accuracy_overall']:.3f} | "
            f"{m['line_item_count_accuracy']:.3f} | {m['auto_approval_precision']:.3f} | {m['review_rate']:.3f} | "
            f"{m['p50_latency_ms']:.1f} | {m['p95_latency_ms']:.1f} | ${m['avg_cost_per_doc_usd']:.5f} |"
        )

    lines.extend(["", "## Per-Field Accuracy (`layout_rules`)", ""])
    for field, acc in summary["layout_rules"]["field_accuracy_by_field"].items():
        lines.append(f"- `{field}`: {acc:.3f}")

    md_path = reports_dir / "benchmark_report.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {json_path}")
    print(f"Wrote {md_path}")
    print("\n" + "\n".join(lines))


if __name__ == "__main__":
    main()
