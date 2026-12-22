"""Document parsing layer preserving both text content and normalized geometry."""

from docufoundry.parsing.base import (
    DocumentParser,
    ParsedDocument,
    ParsedPage,
    TextBlock,
    normalize_bbox,
)
from docufoundry.parsing.layout import format_parsed_document, parse_and_store
from docufoundry.parsing.pdf_parser import PyMuPDFParser

__all__ = [
    "DocumentParser",
    "ParsedDocument",
    "ParsedPage",
    "PyMuPDFParser",
    "TextBlock",
    "format_parsed_document",
    "normalize_bbox",
    "parse_and_store",
]
