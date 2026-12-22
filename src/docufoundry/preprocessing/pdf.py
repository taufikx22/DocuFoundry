"""PDF page rendering to PNG bytes via PyMuPDF (zero Poppler dependency)."""

from __future__ import annotations

import pymupdf


def render_pdf_page_png(data: bytes, page_number: int = 1, dpi: int = 144) -> bytes:
    """Render a 1-indexed PDF page to PNG bytes."""
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if page_number < 1 or page_number > pdf.page_count:
            raise IndexError(f"Page {page_number} out of range (1..{pdf.page_count})")
        page = pdf[page_number - 1]
        pixmap = page.get_pixmap(dpi=dpi, alpha=False)
        return pixmap.tobytes("png")


def render_pdf_pages(data: bytes, dpi: int = 144, max_pages: int = 10) -> list[bytes]:
    """Render up to max_pages PDF pages to PNG bytes."""
    images: list[bytes] = []
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        limit = min(pdf.page_count, max_pages)
        for idx in range(limit):
            pixmap = pdf[idx].get_pixmap(dpi=dpi, alpha=False)
            images.append(pixmap.tobytes("png"))
    return images
