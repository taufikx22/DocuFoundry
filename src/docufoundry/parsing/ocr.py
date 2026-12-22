"""Optional local OCR adapter using pytesseract when installed."""

from __future__ import annotations

import io

from docufoundry.parsing.base import ParsedDocument, ParsedPage, TextBlock, normalize_bbox
from docufoundry.preprocessing.pdf import render_pdf_pages


class TesseractOCRParser:
    """OCR fallback parser for scanned PDFs/images using pytesseract if available."""

    name = "tesseract_ocr"

    def __init__(self, dpi: int = 200) -> None:
        self.dpi = dpi

    @staticmethod
    def is_available() -> bool:
        try:
            import pytesseract

            _ = pytesseract.get_tesseract_version()
            return True
        except Exception:
            return False

    def parse_bytes(self, document_id: str, data: bytes) -> ParsedDocument:
        try:
            import pytesseract
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError(
                "pytesseract and Pillow are required for OCR. Install with: uv sync --extra ocr"
            ) from exc

        is_pdf = data.startswith(b"%PDF-")
        images_bytes = render_pdf_pages(data, dpi=self.dpi) if is_pdf else [data]
        pages: list[ParsedPage] = []

        for page_idx, img_bytes in enumerate(images_bytes, start=1):
            img = Image.open(io.BytesIO(img_bytes))
            width, height = float(img.width), float(img.height)
            tsv = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
            blocks: list[TextBlock] = []
            text_parts: list[str] = []
            for i, word in enumerate(tsv["text"]):
                cleaned = word.strip()
                if not cleaned:
                    continue
                x0 = float(tsv["left"][i])
                y0 = float(tsv["top"][i])
                x1 = x0 + float(tsv["width"][i])
                y1 = y0 + float(tsv["height"][i])
                bbox = normalize_bbox(x0, y0, x1, y1, width, height)
                blocks.append(
                    TextBlock(page=page_idx, block_index=len(blocks), text=cleaned, bbox=bbox)
                )
                text_parts.append(cleaned)

            raw_text = " ".join(text_parts)
            pages.append(
                ParsedPage(
                    page_number=page_idx,
                    width_pt=width,
                    height_pt=height,
                    char_count=len(raw_text),
                    is_likely_scanned=len(raw_text) < 20,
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
