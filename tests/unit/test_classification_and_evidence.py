"""Unit tests for document classifier, IoU, and evidence region verification."""

from __future__ import annotations

from docufoundry.classification.base import DocumentType
from docufoundry.classification.classifier import classify_document
from docufoundry.evidence.regions import FieldEvidence, bbox_iou, verify_evidence_matches_text
from docufoundry.parsing.base import ParsedDocument, ParsedPage, TextBlock


def _doc_with_text(text: str, bbox: tuple[float, float, float, float] = (0.1, 0.1, 0.5, 0.2)) -> ParsedDocument:
    return ParsedDocument(
        document_id="doc_test",
        parser_name="test",
        page_count=1,
        pages=[
            ParsedPage(
                page_number=1,
                width_pt=600,
                height_pt=800,
                char_count=len(text),
                is_likely_scanned=False,
                blocks=[TextBlock(page=1, block_index=0, text=text, bbox=bbox)],
                raw_text=text,
            )
        ],
    )


def test_classifier_distinguishes_all_classes() -> None:
    inv = _doc_with_text("INVOICE\nInvoice No.: INV-1\nBill To\nDue Date\nSubtotal\nTax\nTotal")
    po = _doc_with_text("PURCHASE ORDER\nP.O. No.: PO-9\nOrder Date\nShip To")
    rcpt = _doc_with_text("RECEIPT\nReceipt No.: R-1\nPayment Method: Card ending 1234\nThank you for your purchase.")
    unk = _doc_with_text("Hello world quarterly memo")

    assert classify_document(inv).document_type == DocumentType.INVOICE
    assert classify_document(po).document_type == DocumentType.PURCHASE_ORDER
    assert classify_document(rcpt).document_type == DocumentType.RECEIPT
    assert classify_document(unk).document_type == DocumentType.UNKNOWN


def test_bbox_iou_and_evidence_verification() -> None:
    assert bbox_iou((0.0, 0.0, 0.5, 0.5), (0.0, 0.0, 0.5, 0.5)) == 1.0
    assert bbox_iou((0.0, 0.0, 0.2, 0.2), (0.5, 0.5, 0.8, 0.8)) == 0.0

    parsed = _doc_with_text("Total: USD 1475.00", bbox=(0.6, 0.8, 0.9, 0.85))
    good_ev = FieldEvidence(
        field="total",
        value="1475.00",
        page=1,
        bbox=(0.6, 0.8, 0.9, 0.85),
        source_method="pymupdf_layout",
        confidence=0.95,
    )
    wrong_region_ev = FieldEvidence(
        field="total",
        value="1475.00",
        page=1,
        bbox=(0.0, 0.0, 0.2, 0.1),
        source_method="pymupdf_layout",
        confidence=0.95,
    )
    assert verify_evidence_matches_text(good_ev, parsed) is True
    assert verify_evidence_matches_text(wrong_region_ev, parsed) is False
