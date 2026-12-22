"""Normalized region evidence models and verification helpers (Section 16)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, field_validator

from docufoundry.parsing.base import ParsedDocument


class FieldEvidence(BaseModel):
    """Provenance record tying an extracted field value to a page and region."""

    field: str
    value: str
    page: int = Field(ge=1)
    bbox: tuple[float, float, float, float]
    source_method: str
    confidence: float = Field(ge=0.0, le=1.0)
    snippet: str | None = None

    @field_validator("bbox")
    @classmethod
    def _valid_bbox(
        cls, value: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = value
        if not (0.0 <= x0 <= x1 <= 1.0 and 0.0 <= y0 <= y1 <= 1.0):
            raise ValueError(f"Normalized bbox out of range: {value}")
        return value


def bbox_iou(
    box_a: tuple[float, float, float, float],
    box_b: tuple[float, float, float, float],
) -> float:
    """Compute Intersection-over-Union (IoU) between two normalized boxes."""
    ax0, ay0, ax1, ay1 = box_a
    bx0, by0, bx1, by1 = box_b
    ix0 = max(ax0, bx0)
    iy0 = max(ay0, by0)
    ix1 = min(ax1, bx1)
    iy1 = min(ay1, by1)
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    if inter == 0.0:
        return 0.0
    area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
    area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    union = area_a + area_b - inter
    return round(inter / union, 4) if union > 0 else 0.0


def verify_evidence_matches_text(
    evidence: FieldEvidence,
    parsed: ParsedDocument,
    min_iou: float = 0.2,
) -> bool:
    """Detect evidence mismatches (Exercise 7): confirm region contains value text."""
    page_map = {p.page_number: p for p in parsed.pages}
    page = page_map.get(evidence.page)
    if page is None:
        return False

    needle = evidence.value.strip().lower()
    if not needle:
        return False

    # Check overlapping text blocks on the cited page
    overlapping_text: list[str] = []
    for block in page.blocks:
        if bbox_iou(evidence.bbox, block.bbox) >= min_iou:
            overlapping_text.append(block.text.lower())

    haystack = " ".join(overlapping_text)
    if needle in haystack:
        return True

    # Allow numeric formatting normalization (e.g. "1000.00" vs "1,000.00")
    normalized_needle = needle.replace(",", "")
    normalized_haystack = haystack.replace(",", "")
    if normalized_needle in normalized_haystack:
        return True

    # Allow ISO date normalization (e.g. "2026-09-03" vs "03/09/2026" or "Sep 03, 2026")
    try:
        dt = date.fromisoformat(evidence.value.strip())
    except ValueError:
        return False
    for fmt in ("%d/%m/%Y", "%m/%d/%Y", "%b %d, %Y", "%B %d, %Y", "%d-%m-%Y"):
        if dt.strftime(fmt).lower() in haystack:
            return True
    return False
