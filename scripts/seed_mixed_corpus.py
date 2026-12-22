"""Generate additional purchase order, receipt, and scanned-style PDFs for mixed-corpus evaluation."""

from __future__ import annotations

import json
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = REPO_ROOT / "evaluation" / "datasets" / "mixed_corpus"
GT_PATH = REPO_ROOT / "evaluation" / "annotations" / "mixed_ground_truth.jsonl"


def _render_po(path: Path, po_num: str, order_date: str, vendor: str, currency: str, total: str) -> None:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    w, h = LETTER
    m = 0.7 * inch
    c.setFont("Helvetica-Bold", 18)
    c.drawString(m, h - 0.8 * inch, "PURCHASE ORDER")
    c.setFont("Helvetica", 10)
    c.drawString(m, h - 1.2 * inch, f"P.O. No.: {po_num}")
    c.drawString(m, h - 1.45 * inch, f"Order Date: {order_date}")
    c.drawString(m, h - 1.7 * inch, f"Vendor: {vendor}")
    c.drawString(m, h - 1.95 * inch, f"Currency: {currency}")
    c.drawString(m, h - 2.35 * inch, "SHIP TO: DocuFoundry Demo Warehouse, Dock B")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(m, h - 2.9 * inch, f"Total: {currency} {total}")
    c.save()


def _render_receipt(path: Path, rcpt_num: str, rcpt_date: str, merchant: str, currency: str, total: str) -> None:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    w, h = LETTER
    m = 0.7 * inch
    c.setFont("Helvetica-Bold", 18)
    c.drawString(m, h - 0.8 * inch, "RECEIPT")
    c.setFont("Helvetica", 10)
    c.drawString(m, h - 1.2 * inch, f"Receipt No.: {rcpt_num}")
    c.drawString(m, h - 1.45 * inch, f"Date: {rcpt_date}")
    c.drawString(m, h - 1.7 * inch, f"Merchant: {merchant}")
    c.drawString(m, h - 1.95 * inch, f"Currency: {currency}")
    c.drawString(m, h - 2.35 * inch, "Payment Method: Card ending 4242")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(m, h - 2.8 * inch, f"Total: {currency} {total}")
    c.setFont("Helvetica", 9)
    c.drawString(m, h - 3.2 * inch, "Thank you for your purchase.")
    c.save()


def _render_blank_scan(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    # Image-less blank page simulating failed OCR / unparsed scan
    c.rect(72, 650, 200, 60, fill=0, stroke=1)
    c.save()


def main() -> None:
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    GT_PATH.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, object]] = []

    for i in range(1, 6):
        fname = f"po_{i:03d}.pdf"
        po_num = f"PO-2026-{200 + i}"
        dt = f"2026-07-{10 + i:02d}"
        vendor = f"Supplier Group {i} Ltd"
        total = f"{1500 + i * 250:.2f}"
        _render_po(CORPUS_DIR / fname, po_num, dt, vendor, "USD", total)
        records.append({
            "filename": fname,
            "document_type": "purchase_order",
            "fields": {"po_number": po_num, "order_date": dt, "vendor_name": vendor, "currency": "USD", "total": total},
            "line_items": [],
            "edge_case": "none",
        })

    for i in range(1, 6):
        fname = f"receipt_{i:03d}.pdf"
        rcpt_num = f"RCPT-{500 + i}"
        dt = f"2026-08-{i:02d}"
        merchant = f"City Cafe {i}"
        total = f"{25.50 + i * 7.25:.2f}"
        _render_receipt(CORPUS_DIR / fname, rcpt_num, dt, merchant, "USD", total)
        records.append({
            "filename": fname,
            "document_type": "receipt",
            "fields": {"receipt_number": rcpt_num, "receipt_date": dt, "merchant_name": merchant, "currency": "USD", "total": total},
            "line_items": [],
            "edge_case": "none",
        })

    scan_fname = "scan_no_text_001.pdf"
    _render_blank_scan(CORPUS_DIR / scan_fname)
    records.append({
        "filename": scan_fname,
        "document_type": "unknown",
        "fields": {},
        "line_items": [],
        "edge_case": "no_embedded_text_scan",
    })

    with GT_PATH.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")

    print(f"Generated {len(records)} mixed-corpus documents in {CORPUS_DIR}")


if __name__ == "__main__":
    main()
