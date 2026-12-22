"""Structured extraction layer for invoices, purchase orders, receipts, and tables."""

from docufoundry.extraction.base import (
    ExtractionOutput,
    ExtractorBackend,
    ProviderBackendError,
)
from docufoundry.extraction.invoice import (
    Invoice,
    LineItem,
    extract_invoice_from_layout,
    extract_invoice_simple_text,
)
from docufoundry.extraction.providers import (
    ExternalVLMExtractor,
    LayoutRulesExtractor,
    SimpleTextExtractor,
    build_extractor,
)
from docufoundry.extraction.purchase_order import (
    PurchaseOrder,
    extract_purchase_order_from_layout,
)
from docufoundry.extraction.receipt import (
    Receipt,
    extract_receipt_from_layout,
)

__all__ = [
    "ExternalVLMExtractor",
    "ExtractionOutput",
    "ExtractorBackend",
    "Invoice",
    "LayoutRulesExtractor",
    "LineItem",
    "ProviderBackendError",
    "PurchaseOrder",
    "Receipt",
    "SimpleTextExtractor",
    "build_extractor",
    "extract_invoice_from_layout",
    "extract_invoice_simple_text",
    "extract_purchase_order_from_layout",
    "extract_receipt_from_layout",
]
