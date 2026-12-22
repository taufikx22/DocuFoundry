"""CLI for DocuFoundry (ingest, list, parse, process, worker, serve, review, ask, analytics, export-feedback)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from docufoundry.config import load_config
from docufoundry.ingestion.uploader import ingest_path
from docufoundry.orchestration.jobs import process_document, run_worker_once
from docufoundry.parsing.layout import format_parsed_document, parse_and_store
from docufoundry.parsing.pdf_parser import PyMuPDFParser
from docufoundry.qa import answer_question
from docufoundry.review.decisions import ReviewDecisionRequest, apply_review_decision
from docufoundry.review.feedback import export_feedback_jsonl
from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import build_object_store


def _build_stores(config_path: str | None):
    cfg = load_config(config_path)
    object_store = build_object_store(cfg.storage)
    metadata_store = MetadataStore(cfg.metadata.db_path)
    return cfg, object_store, metadata_store


def cmd_ingest(args: argparse.Namespace) -> int:
    cfg, object_store, metadata_store = _build_stores(args.config)
    results = ingest_path(
        Path(args.path),
        object_store=object_store,
        metadata_store=metadata_store,
        config=cfg.ingestion,
    )
    if not results:
        print(f"No supported files found at {args.path}")
        return 1

    new_count = 0
    dup_count = 0
    for res in results:
        doc = res.document
        tag = "DUPLICATE" if res.is_duplicate else "INGESTED "
        if res.is_duplicate:
            dup_count += 1
        else:
            new_count += 1
        print(
            f"[{tag}] {doc.document_id} | {doc.filename:<20} | "
            f"{doc.page_count}p | sha256={doc.sha256[:12]}... | {doc.object_key}"
        )

    print(f"\nSummary: {new_count} ingested, {dup_count} exact duplicate(s) skipped.")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    _cfg, _object_store, metadata_store = _build_stores(args.config)
    docs = metadata_store.list_documents()
    if not docs:
        print("No documents ingested yet.")
        return 0
    for doc in docs:
        print(
            f"{doc.document_id} | {doc.status.value:<15} | {doc.filename:<20} | "
            f"{doc.page_count}p | {doc.size_bytes:>8} B | {doc.sha256[:12]}..."
        )
    print(f"\nTotal: {len(docs)} document(s).")
    return 0


def cmd_parse(args: argparse.Namespace) -> int:
    cfg, object_store, metadata_store = _build_stores(args.config)
    parser = PyMuPDFParser(min_chars_for_digital_page=cfg.parsing.min_chars_for_digital_page)
    parsed = parse_and_store(
        document_id=args.document_id,
        parser=parser,
        object_store=object_store,
        metadata_store=metadata_store,
        pipeline_version=cfg.pipeline_version,
    )
    print(parsed.model_dump_json(indent=2) if args.json else format_parsed_document(parsed))
    return 0


def cmd_process(args: argparse.Namespace) -> int:
    cfg, object_store, metadata_store = _build_stores(args.config)
    if args.all:
        docs = metadata_store.list_documents()
        for doc in docs:
            outcome = process_document(doc.document_id, object_store, metadata_store, cfg)
            print(
                f"{outcome.document_id} | {outcome.document_type:<14} | {outcome.status.value:<15} | "
                f"conf={outcome.confidence.final_score:.3f} | route={outcome.route_used} | {outcome.total_duration_ms}ms"
            )
        return 0

    if not args.document_id:
        print("Provide a document_id or --all", file=sys.stderr)
        return 1
    outcome = process_document(args.document_id, object_store, metadata_store, cfg)
    print(outcome.model_dump_json(indent=2))
    return 0


def cmd_worker(args: argparse.Namespace) -> int:
    cfg, object_store, metadata_store = _build_stores(args.config)
    processed = 0
    while True:
        outcome = run_worker_once(object_store, metadata_store, cfg)
        if outcome is not None:
            processed += 1
            print(f"[WORKER] {outcome.document_id} -> {outcome.status.value} ({outcome.total_duration_ms}ms)")
        elif args.once:
            break
        else:
            time.sleep(cfg.worker.poll_interval_seconds)
    print(f"Worker finished ({processed} job(s) processed).")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from docufoundry.api.app import create_app

    app = create_app(config_path=args.config)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    _cfg, _object_store, metadata_store = _build_stores(args.config)
    doc = metadata_store.get_document(args.document_id)
    if doc is None:
        print(f"Document not found: {args.document_id}", file=sys.stderr)
        return 1
    payload = {
        "document": doc.model_dump(mode="json"),
        "pages": [p.model_dump(mode="json") for p in metadata_store.get_pages(args.document_id)],
        "artifacts": metadata_store.get_artifacts(args.document_id),
        "result": metadata_store.get_latest_result(args.document_id),
        "trace": metadata_store.get_trace_spans(args.document_id),
    }
    print(json.dumps(payload, indent=2))
    return 0


def cmd_ask(args: argparse.Namespace) -> int:
    _cfg, _object_store, metadata_store = _build_stores(args.config)
    ans = answer_question(args.document_id, args.question, metadata_store)
    print(ans.model_dump_json(indent=2))
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    _cfg, _object_store, metadata_store = _build_stores(args.config)
    corrections = json.loads(args.corrections) if args.corrections else {}
    res = apply_review_decision(
        args.document_id,
        ReviewDecisionRequest(
            action=args.action,
            reviewer=args.reviewer,
            reason=args.reason,
            corrections=corrections,
        ),
        metadata_store,
    )
    print(json.dumps(res, indent=2))
    return 0


def cmd_analytics(args: argparse.Namespace) -> int:
    _cfg, _object_store, metadata_store = _build_stores(args.config)
    print(json.dumps(metadata_store.analytics_summary(), indent=2))
    return 0


def cmd_export_feedback(args: argparse.Namespace) -> int:
    _cfg, _object_store, metadata_store = _build_stores(args.config)
    count = export_feedback_jsonl(metadata_store, args.output)
    print(f"Exported {count} review decision(s) to {args.output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docufoundry", description="DocuFoundry CLI.")
    parser.add_argument("--config", default="configs/local.yaml", help="Path to YAML config file.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ingest", help="Ingest a PDF/image file or directory.")
    p.add_argument("path")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("list", help="List ingested documents.")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("parse", help="Run baseline PyMuPDF parser on a document.")
    p.add_argument("document_id")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_parse)

    p = sub.add_parser("process", help="Run full routed pipeline (parse/classify/extract/validate).")
    p.add_argument("document_id", nargs="?")
    p.add_argument("--all", action="store_true")
    p.set_defaults(func=cmd_process)

    p = sub.add_parser("worker", help="Run durable job queue worker.")
    p.add_argument("--once", action="store_true")
    p.set_defaults(func=cmd_worker)

    p = sub.add_parser("serve", help="Start FastAPI server and Review UI.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("inspect", help="Inspect document metadata, result, and trace.")
    p.add_argument("document_id")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("ask", help="Ask a grounded question over an extracted document.")
    p.add_argument("document_id")
    p.add_argument("question")
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("review", help="Submit a human review decision.")
    p.add_argument("document_id")
    p.add_argument("action", choices=["approve", "correct", "reject"])
    p.add_argument("--reviewer", default="cli-reviewer")
    p.add_argument("--reason", default=None)
    p.add_argument("--corrections", default=None, help="JSON object of corrected fields.")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("analytics", help="Print warehouse analytics summary JSON.")
    p.set_defaults(func=cmd_analytics)

    p = sub.add_parser("export-feedback", help="Export review decisions to JSONL.")
    p.add_argument("output", default="evaluation/feedback.jsonl", nargs="?")
    p.set_defaults(func=cmd_export_feedback)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
