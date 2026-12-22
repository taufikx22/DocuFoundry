"""Baseline digital PDF parser built on PyMuPDF (fitz)."""

from __future__ import annotations

import pymupdf

from docufoundry.parsing.base import (
    ParsedDocument,
    ParsedPage,
    TextBlock,
    normalize_bbox,
)


class PyMuPDFParser:
    """Extract text blocks and normalized bounding boxes from digital PDFs.

    Pages whose extracted character count falls below ``min_chars_for_digital_page``
    are flagged with ``is_likely_scanned=True`` so later routing stages (M9) can
    send them to OCR or a vision-language model instead of trusting empty text.
    """

    name = "pymupdf"

    def __init__(self, min_chars_for_digital_page: int = 40) -> None:
        self.min_chars_for_digital_page = min_chars_for_digital_page

    def parse_bytes(self, document_id: str, data: bytes) -> ParsedDocument:
        pages: list[ParsedPage] = []

        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            for page_idx, page in enumerate(pdf, start=1):
                rect = page.rect
                width = float(rect.width)
                height = float(rect.height)

                # "blocks" returns tuples: (x0, y0, x1, y1, text, block_no, block_type)
                # block_type == 0 means text block (1 is image block).
                raw_blocks = page.get_text("blocks", sort=True)
                blocks: list[TextBlock] = []
                text_parts: list[str] = []

                for item in raw_blocks:
                    x0, y0, x1, y1, text, _block_no, block_type = item
                    if block_type != 0:
                        continue
                    cleaned = text.strip()
                    if not cleaned:
                        continue
                    bbox = normalize_bbox(x0, y0, x1, y1, width, height)
                    blocks.append(
                        TextBlock(
                            page=page_idx,
                            block_index=len(blocks),
                            text=cleaned,
                            bbox=bbox,
                        )
                    )
                    text_parts.append(cleaned)

                raw_text = "\n".join(text_parts)
                char_count = sum(len(part) for part in text_parts)
                pages.append(
                    ParsedPage(
                        page_number=page_idx,
                        width_pt=width,
                        height_pt=height,
                        char_count=char_count,
                        is_likely_scanned=char_count < self.min_chars_for_digital_page,
                        blocks=blocks,
                        raw_text=raw_text,
                    )
                )

        return ParsedDocument(
            document_id=document_id,
            parser_name=self.name,
            page_count=len(pages),
            pages=pages,
        )
