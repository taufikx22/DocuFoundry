"""Text/OCR quality estimation heuristics for routing & confidence scoring."""

from __future__ import annotations

from docufoundry.parsing.base import ParsedDocument


def estimate_ocr_quality(parsed: ParsedDocument) -> float:
    """Estimate text extraction quality in [0.0, 1.0] from parsed page signals."""
    if parsed.page_count == 0:
        return 0.0

    scanned_pages = sum(1 for p in parsed.pages if p.is_likely_scanned)
    digital_ratio = 1.0 - (scanned_pages / parsed.page_count)

    text = parsed.full_text
    if not text.strip():
        return 0.0

    # Measure ratio of printable alnum/punctuation characters vs replacement/garbled glyphs
    total_chars = len(text)
    garbled = text.count("\ufffd")
    clean_ratio = max(0.0, 1.0 - (garbled / total_chars))

    return round(max(0.0, min(1.0, 0.75 * digital_ratio + 0.25 * clean_ratio)), 4)
