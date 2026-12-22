"""Parser interface and normalized layout representation models (Section 14)."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field, field_validator


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def normalize_bbox(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    page_width: float,
    page_height: float,
) -> tuple[float, float, float, float]:
    """Convert absolute point coordinates to normalized [0.0, 1.0] top-left bbox."""
    if page_width <= 0 or page_height <= 0:
        raise ValueError(f"Page dimensions must be positive, got ({page_width}, {page_height})")
    nx0 = round(_clamp01(x0 / page_width), 4)
    ny0 = round(_clamp01(y0 / page_height), 4)
    nx1 = round(_clamp01(x1 / page_width), 4)
    ny1 = round(_clamp01(y1 / page_height), 4)
    # Ensure ordering even on degenerate/rotated glyphs
    return (min(nx0, nx1), min(ny0, ny1), max(nx0, nx1), max(ny0, ny1))


class TextBlock(BaseModel):
    """Text region anchored to a page with normalized bounding-box coordinates."""

    page: int = Field(ge=1)
    block_index: int = Field(ge=0)
    text: str
    bbox: tuple[float, float, float, float]

    @field_validator("bbox")
    @classmethod
    def _validate_bbox(
        cls, value: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = value
        if not (0.0 <= x0 <= x1 <= 1.0 and 0.0 <= y0 <= y1 <= 1.0):
            raise ValueError(f"Normalized bbox must satisfy 0 <= min <= max <= 1, got {value}")
        return value


class ParsedPage(BaseModel):
    page_number: int = Field(ge=1)
    width_pt: float = Field(gt=0)
    height_pt: float = Field(gt=0)
    char_count: int = Field(ge=0)
    is_likely_scanned: bool = False
    blocks: list[TextBlock] = Field(default_factory=list)
    raw_text: str = ""


class ParsedDocument(BaseModel):
    document_id: str
    parser_name: str
    page_count: int = Field(ge=0)
    pages: list[ParsedPage] = Field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n\n".join(page.raw_text for page in self.pages)


class DocumentParser(Protocol):
    """Common interface for baseline PDF parsers, OCR engines, and vision adapters."""

    name: str

    def parse_bytes(self, document_id: str, data: bytes) -> ParsedDocument:
        """Parse raw document bytes into a ParsedDocument with normalized bboxes."""
        ...
