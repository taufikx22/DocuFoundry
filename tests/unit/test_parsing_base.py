"""Unit tests for normalized bounding boxes and layout validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from docufoundry.parsing.base import TextBlock, normalize_bbox


def test_normalize_bbox_basic() -> None:
    bbox = normalize_bbox(100, 200, 300, 400, page_width=1000, page_height=800)
    assert bbox == (0.1, 0.25, 0.3, 0.5)


def test_normalize_bbox_clamps_out_of_bounds() -> None:
    bbox = normalize_bbox(-10, -5, 1200, 900, page_width=1000, page_height=800)
    assert bbox == (0.0, 0.0, 1.0, 1.0)


def test_normalize_bbox_orders_swapped_coords() -> None:
    bbox = normalize_bbox(300, 400, 100, 200, page_width=1000, page_height=800)
    assert bbox == (0.1, 0.25, 0.3, 0.5)


def test_normalize_bbox_rejects_non_positive_dimensions() -> None:
    with pytest.raises(ValueError):
        normalize_bbox(0, 0, 10, 10, page_width=0, page_height=800)


def test_text_block_rejects_invalid_bbox() -> None:
    with pytest.raises(ValidationError):
        TextBlock(page=1, block_index=0, text="bad", bbox=(0.8, 0.2, 0.4, 0.5))
