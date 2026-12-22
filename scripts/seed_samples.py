"""Generate 25 deterministic synthetic invoice PDFs for DocuFoundry M0-M2.

Writes:
  - data/samples/invoice_001.pdf ... invoice_025.pdf
  - data/manifests/samples_manifest.csv
  - data/manifests/ground_truth.jsonl

All data is 100% fictional and generated from a fixed seed.
"""

from __future__ import annotations

import csv
import json
import random
import shutil
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO_ROOT / "data" / "samples"
MANIFESTS_DIR = REPO_ROOT / "data" / "manifests"

TEMPLATES = ("classic", "modern_split", "compact_grid", "corporate_banner")

VENDORS = [
    ("Northwind Components Ltd", "42 Harbor Way, Seattle, WA 98101", "TAX-NW-8821"),
    ("Apex Industrial Supply", "118 Foundry Rd, Austin, TX 78702", "TAX-AP-4410"),
    ("Meridian Freight Systems", "77 Dockland Ave, Chicago, IL 60607", "TAX-MF-3302"),
    ("Kaveri Precision Tools Pvt Ltd", "14 Peenya Industrial Area, Bengaluru 560058", "GSTIN-29AABCK1234F1Z5"),
    ("Solstice Cloud Services", "900 Market St, San Francisco, CA 94102", "TAX-SC-7719"),
    ("Vanguard Office Solutions", "5 Kingfisher Sq, London EC1V 9LB", "VAT-GB-554129801"),
    ("Helios Electrical GmbH", "23 Industriestrasse, 80331 Munich, Germany", "VAT-DE-298441022"),
    ("Orion Packaging Corp", "310 Logistics Blvd, Newark, NJ 07102", "TAX-OP-6198"),
]

CUSTOMERS = [
    ("DocuFoundry Demo Corp", "100 Enterprise Way, Suite 400, New York, NY 10001"),
    ("Cobalt Manufacturing Inc", "55 Mill St, Pittsburgh, PA 15222"),
    ("Harborline Retail Group", "220 Pier Rd, Boston, MA 02210"),
]

ITEMS = [
    ("Industrial Sensor Module v2", Decimal("145.00")),
    ("High-Temp Gasket Kit", Decimal("32.50")),
    ("Cloud Storage Allocation (TB)", Decimal("28.00")),
    ("CNC Calibration Service", Decimal("420.00")),
    ("Corrugated Shipping Crate", Decimal("18.75")),
    ("Shielded Ethernet Cable (50m)", Decimal("64.00")),
    ("Thermal Label Printer Roll", Decimal("12.40")),
    ("Annual Support Subscription", Decimal("890.00")),
    ("Steel Mounting Bracket", Decimal("24.50")),
    ("Hydraulic Valve Assembly", Decimal("310.00")),
    ("Barcode Scanner Handheld", Decimal("175.00")),
    ("Safety Inspection Visit", Decimal("250.00")),
    ("Server Rack PDU Unit", Decimal("395.00")),
    ("Packaging Foam Inserts", Decimal("15.20")),
    ("PCB Fabrication Batch", Decimal("540.00")),
]

CURRENCY_CONFIG = {
    "USD": {"prefix": "USD ", "tax_rate": Decimal("0.08")},
    "INR": {"prefix": "INR ", "tax_rate": Decimal("0.18")},
    "EUR": {"prefix": "EUR ", "tax_rate": Decimal("0.19")},
    "GBP": {"prefix": "GBP ", "tax_rate": Decimal("0.20")},
}


@dataclass(frozen=True)
class LineItemSpec:
    description: str
    quantity: int
    unit_price: str
    line_total: str


@dataclass(frozen=True)
class InvoiceSpec:
    filename: str
    document_id_hint: str
    template: str
    invoice_number: str
    invoice_date: str
    due_date: str | None
    display_date_format: str
    vendor_name: str
    vendor_address: str
    vendor_tax_id: str
    customer_name: str
    customer_address: str
    currency: str
    currency_prefix: str
    tax_rate: str
    subtotal: str
    tax: str
    total: str
    printed_total: str
    line_items: list[LineItemSpec]
    page_count: int
    edge_case: str
    notes: str


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def format_display_date(iso_date: str, fmt: str) -> str:
    d = date.fromisoformat(iso_date)
    if fmt == "iso":
        return d.strftime("%Y-%m-%d")
    if fmt == "dmy":
        return d.strftime("%d/%m/%Y")
    return d.strftime("%b %d, %Y")


def build_specs(seed: int = 42, count: int = 25) -> list[InvoiceSpec]:
    rng = random.Random(seed)
    base_date = date(2026, 6, 1)
    currencies = list(CURRENCY_CONFIG.keys())
    date_formats = ["iso", "dmy", "mdy"]
    specs: list[InvoiceSpec] = []

    for idx in range(1, count + 1):
        filename = f"invoice_{idx:03d}.pdf"
        template = TEMPLATES[(idx - 1) % len(TEMPLATES)]
        vendor_name, vendor_addr, vendor_tax = VENDORS[(idx - 1) % len(VENDORS)]
        customer_name, customer_addr = CUSTOMERS[(idx - 1) % len(CUSTOMERS)]
        currency = currencies[(idx - 1) % len(currencies)]
        if vendor_name.startswith("Kaveri"):
            currency = "INR"
        elif vendor_name.startswith("Helios"):
            currency = "EUR"
        elif vendor_name.startswith("Vanguard"):
            currency = "GBP"

        cfg = CURRENCY_CONFIG[currency]
        tax_rate: Decimal = cfg["tax_rate"]
        scale = Decimal("80.00") if currency == "INR" else Decimal("1.00")

        inv_date = base_date + timedelta(days=rng.randint(0, 120))
        due_date: str | None = (inv_date + timedelta(days=rng.choice([15, 30, 45]))).isoformat()
        date_fmt = date_formats[(idx - 1) % len(date_formats)]
        edge_case = "none"
        notes = "Payment due within agreed net terms. Please reference invoice number."

        # Deliberate edge cases on the last 4 invoices (plus a multi-page table on #18)
        if idx == 18:
            num_items = 28
            edge_case = "multipage_dense_table"
        elif idx == 22:
            num_items = 24
            edge_case = "multipage_dense_table"
        elif idx == 23:
            num_items = 4
            edge_case = "arithmetic_mismatch"
            notes = "DELIBERATE TEST FIXTURE: printed total differs from subtotal + tax."
        elif idx == 24:
            num_items = 3
            due_date = None
            edge_case = "missing_due_date"
        elif idx == 25:
            # Will be copied byte-for-byte from invoice_001.pdf
            first = specs[0]
            specs.append(
                replace(
                    first,
                    filename=filename,
                    document_id_hint=f"sample_{idx:03d}",
                    edge_case="exact_duplicate_of_001",
                )
            )
            continue
        else:
            num_items = rng.randint(2, 7)

        items: list[LineItemSpec] = []
        subtotal = Decimal("0.00")
        for _ in range(num_items):
            desc, base_price = rng.choice(ITEMS)
            qty = rng.randint(1, 25)
            unit_price = money(base_price * scale * Decimal(str(rng.uniform(0.85, 1.2))))
            line_total = money(unit_price * qty)
            subtotal += line_total
            items.append(
                LineItemSpec(
                    description=desc,
                    quantity=qty,
                    unit_price=f"{unit_price:.2f}",
                    line_total=f"{line_total:.2f}",
                )
            )

        subtotal = money(subtotal)
        tax = money(subtotal * tax_rate)
        total = money(subtotal + tax)
        printed_total = money(total + (Decimal("125.00") if currency != "INR" else Decimal("1250.00"))) if edge_case == "arithmetic_mismatch" else total

        inv_num = f"INV-2026-{1000 + idx}"
        # Estimate page count based on line-item capacity
        page_count = 1 if num_items <= 16 else 2

        specs.append(
            InvoiceSpec(
                filename=filename,
                document_id_hint=f"sample_{idx:03d}",
                template=template,
                invoice_number=inv_num,
                invoice_date=inv_date.isoformat(),
                due_date=due_date,
                display_date_format=date_fmt,
                vendor_name=vendor_name,
                vendor_address=vendor_addr,
                vendor_tax_id=vendor_tax,
                customer_name=customer_name,
                customer_address=customer_addr,
                currency=currency,
                currency_prefix=str(cfg["prefix"]),
                tax_rate=f"{tax_rate:.2f}",
                subtotal=f"{subtotal:.2f}",
                tax=f"{tax:.2f}",
                total=f"{total:.2f}",
                printed_total=f"{printed_total:.2f}",
                line_items=items,
                page_count=page_count,
                edge_case=edge_case,
                notes=notes,
            )
        )

    return specs


def _accent_color(template: str) -> colors.Color:
    palette = {
        "classic": colors.HexColor("#1F2937"),
        "modern_split": colors.HexColor("#0F766E"),
        "compact_grid": colors.HexColor("#1D4ED8"),
        "corporate_banner": colors.HexColor("#374151"),
    }
    return palette[template]


def render_invoice_pdf(spec: InvoiceSpec, output_path: Path) -> int:
    pagesize = A4 if spec.currency in {"EUR", "GBP", "INR"} else LETTER
    width, height = pagesize
    c = canvas.Canvas(str(output_path), pagesize=pagesize)
    accent = _accent_color(spec.template)
    margin = 0.65 * inch

    def draw_header(page_num: int) -> float:
        if spec.template == "corporate_banner":
            c.setFillColor(accent)
            c.rect(0, height - 1.15 * inch, width, 1.15 * inch, fill=1, stroke=0)
            c.setFillColor(colors.white)
            c.setFont("Helvetica-Bold", 20)
            c.drawString(margin, height - 0.62 * inch, spec.vendor_name)
            c.setFont("Helvetica", 9)
            c.drawString(margin, height - 0.85 * inch, spec.vendor_address)
            c.setFont("Helvetica-Bold", 16)
            c.drawRightString(width - margin, height - 0.62 * inch, "INVOICE")
            c.setFont("Helvetica", 9)
            c.drawRightString(width - margin, height - 0.85 * inch, f"Page {page_num}")
            c.setFillColor(colors.black)
            y_cursor = height - 1.55 * inch
        elif spec.template == "modern_split":
            c.setFillColor(accent)
            c.rect(margin, height - 0.92 * inch, 6, 0.55 * inch, fill=1, stroke=0)
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold", 16)
            c.drawString(margin + 14, height - 0.60 * inch, spec.vendor_name)
            c.setFont("Helvetica", 9)
            c.drawString(margin + 14, height - 0.80 * inch, f"{spec.vendor_address} | {spec.vendor_tax_id}")
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 22)
            c.drawRightString(width - margin, height - 0.64 * inch, "INVOICE")
            c.setFillColor(colors.black)
            c.setFont("Helvetica", 9)
            c.drawRightString(width - margin, height - 0.84 * inch, f"Page {page_num}")
            y_cursor = height - 1.35 * inch
        elif spec.template == "compact_grid":
            c.setStrokeColor(accent)
            c.setLineWidth(1.5)
            c.line(margin, height - 0.45 * inch, width - margin, height - 0.45 * inch)
            c.setFont("Helvetica-Bold", 14)
            c.drawString(margin, height - 0.72 * inch, f"INVOICE - {spec.invoice_number}")
            c.setFont("Helvetica", 9)
            c.drawString(margin, height - 0.92 * inch, spec.vendor_name)
            c.drawRightString(width - margin, height - 0.72 * inch, f"Tax ID: {spec.vendor_tax_id}")
            c.drawRightString(width - margin, height - 0.92 * inch, f"Page {page_num}")
            y_cursor = height - 1.30 * inch
        else:
            c.setFont("Helvetica-Bold", 18)
            c.drawString(margin, height - 0.72 * inch, "INVOICE")
            c.setFont("Helvetica-Bold", 12)
            c.drawRightString(width - margin, height - 0.68 * inch, spec.vendor_name)
            c.setFont("Helvetica", 9)
            c.drawRightString(width - margin, height - 0.86 * inch, spec.vendor_address)
            c.drawRightString(width - margin, height - 1.02 * inch, f"Tax ID: {spec.vendor_tax_id}")
            c.setStrokeColor(accent)
            c.setLineWidth(1)
            c.line(margin, height - 1.18 * inch, width - margin, height - 1.18 * inch)
            y_cursor = height - 1.48 * inch

        if page_num == 1:
            # Bill-to block (left) and invoice metadata block (right)
            c.setFont("Helvetica-Bold", 9)
            c.setFillColor(accent)
            c.drawString(margin, y_cursor, "BILL TO")
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold", 10)
            c.drawString(margin, y_cursor - 15, spec.customer_name)
            c.setFont("Helvetica", 9)
            c.drawString(margin, y_cursor - 29, spec.customer_address)
            c.drawString(margin, y_cursor - 45, f"Vendor Tax ID: {spec.vendor_tax_id}")

            meta_x = width - margin - 2.35 * inch
            meta_rows = [
                ("Invoice No.:", spec.invoice_number),
                ("Invoice Date:", format_display_date(spec.invoice_date, spec.display_date_format)),
                (
                    "Due Date:",
                    format_display_date(spec.due_date, spec.display_date_format) if spec.due_date else "N/A",
                ),
                ("Currency:", spec.currency),
            ]
            row_y = y_cursor
            for label, val in meta_rows:
                c.setFont("Helvetica-Bold", 9)
                c.drawString(meta_x, row_y, label)
                c.setFont("Helvetica", 9)
                c.drawRightString(width - margin, row_y, val)
                row_y -= 14

            return y_cursor - 74

        return y_cursor - 12

    def draw_table_header(y_pos: float) -> float:
        c.setFillColor(accent)
        c.rect(margin, y_pos - 18, width - 2 * margin, 22, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(margin + 8, y_pos - 11, "Description")
        c.drawRightString(width - margin - 2.25 * inch, y_pos - 11, "Qty")
        c.drawRightString(width - margin - 1.15 * inch, y_pos - 11, "Unit Price")
        c.drawRightString(width - margin - 8, y_pos - 11, "Line Total")
        c.setFillColor(colors.black)
        return y_pos - 32

    page_num = 1
    y = draw_header(page_num)
    y = draw_table_header(y)
    bottom_reserve = 2.05 * inch
    row_height = 20

    for idx, item in enumerate(spec.line_items):
        if y < bottom_reserve:
            c.setFont("Helvetica", 8)
            c.setFillColor(colors.grey)
            c.drawString(margin, 0.45 * inch, f"Continued on page {page_num + 1} - {spec.invoice_number}")
            c.setFillColor(colors.black)
            c.showPage()
            page_num += 1
            y = draw_header(page_num)
            y = draw_table_header(y)

        if idx % 2 == 1 and spec.template in {"compact_grid", "modern_split"}:
            c.setFillColor(colors.HexColor("#F3F4F6"))
            c.rect(margin, y - 5, width - 2 * margin, row_height, fill=1, stroke=0)
            c.setFillColor(colors.black)

        c.setFont("Helvetica", 9)
        c.drawString(margin + 8, y, item.description)
        c.drawRightString(width - margin - 2.25 * inch, y, str(item.quantity))
        c.drawRightString(width - margin - 1.15 * inch, y, f"{spec.currency_prefix}{item.unit_price}")
        c.drawRightString(width - margin - 8, y, f"{spec.currency_prefix}{item.line_total}")

        c.setStrokeColor(colors.HexColor("#E5E7EB"))
        c.setLineWidth(0.5)
        c.line(margin, y - 5, width - margin, y - 5)
        y -= row_height

    # Totals block
    totals_y = max(y - 16, 1.45 * inch)
    label_x = width - margin - 2.2 * inch
    tax_pct = int(Decimal(spec.tax_rate) * 100)

    c.setFont("Helvetica", 9.5)
    c.drawString(label_x, totals_y, "Subtotal:")
    c.drawRightString(width - margin - 8, totals_y, f"{spec.currency_prefix}{spec.subtotal}")

    c.drawString(label_x, totals_y - 18, f"Tax ({tax_pct}%):")
    c.drawRightString(width - margin - 8, totals_y - 18, f"{spec.currency_prefix}{spec.tax}")

    c.setStrokeColor(accent)
    c.setLineWidth(1.2)
    c.line(label_x, totals_y - 28, width - margin, totals_y - 28)

    c.setFont("Helvetica-Bold", 11)
    c.drawString(label_x, totals_y - 46, "Total:")
    c.drawRightString(width - margin - 8, totals_y - 46, f"{spec.currency_prefix}{spec.printed_total}")

    # Footer / notes
    c.setFont("Helvetica", 8)
    c.setFillColor(colors.HexColor("#4B5563"))
    c.drawString(margin, 0.72 * inch, f"Notes: {spec.notes}")
    c.drawString(margin, 0.52 * inch, "Synthetic test fixture generated by DocuFoundry scripts/seed_samples.py")
    c.setFillColor(colors.black)

    c.save()
    return page_num


def main() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    MANIFESTS_DIR.mkdir(parents=True, exist_ok=True)

    specs = build_specs(seed=42, count=25)
    manifest_rows: list[dict[str, str | int]] = []
    ground_truth_records: list[dict[str, object]] = []

    for spec in specs:
        out_path = SAMPLES_DIR / spec.filename
        if spec.edge_case == "exact_duplicate_of_001":
            shutil.copyfile(SAMPLES_DIR / "invoice_001.pdf", out_path)
            actual_pages = manifest_rows[0]["page_count"]
        else:
            actual_pages = render_invoice_pdf(spec, out_path)

        manifest_rows.append(
            {
                "document_id_hint": spec.document_id_hint,
                "filename": spec.filename,
                "template": spec.template,
                "currency": spec.currency,
                "invoice_number": spec.invoice_number,
                "line_item_count": len(spec.line_items),
                "page_count": actual_pages,
                "edge_case": spec.edge_case,
            }
        )
        ground_truth_records.append(
            {
                "filename": spec.filename,
                "document_type": "invoice",
                "invoice_number": spec.invoice_number,
                "invoice_date": spec.invoice_date,
                "due_date": spec.due_date,
                "vendor_name": spec.vendor_name,
                "currency": spec.currency,
                "subtotal": spec.subtotal,
                "tax": spec.tax,
                "total": spec.total,
                "printed_total": spec.printed_total,
                "edge_case": spec.edge_case,
                "line_items": [asdict(li) for li in spec.line_items],
            }
        )

    manifest_path = MANIFESTS_DIR / "samples_manifest.csv"
    with manifest_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(manifest_rows[0].keys()))
        writer.writeheader()
        writer.writerows(manifest_rows)

    gt_path = MANIFESTS_DIR / "ground_truth.jsonl"
    with gt_path.open("w", encoding="utf-8") as f:
        for record in ground_truth_records:
            f.write(json.dumps(record) + "\n")

    print(f"Generated {len(specs)} sample PDFs in {SAMPLES_DIR}")
    print(f"Wrote manifest to {manifest_path}")
    print(f"Wrote ground truth to {gt_path}")


if __name__ == "__main__":
    main()
