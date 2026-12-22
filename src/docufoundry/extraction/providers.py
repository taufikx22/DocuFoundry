"""Pluggable extraction backends (layout rules, plain-text baseline, external VLM)."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx

from docufoundry.classification.base import DocumentType
from docufoundry.config import ExtractionConfig
from docufoundry.extraction.base import ExtractionOutput, ExtractorBackend, ProviderBackendError
from docufoundry.extraction.invoice import extract_invoice_from_layout, extract_invoice_simple_text
from docufoundry.extraction.purchase_order import extract_purchase_order_from_layout
from docufoundry.extraction.receipt import extract_receipt_from_layout
from docufoundry.parsing.base import ParsedDocument


class LayoutRulesExtractor:
    """Deterministic layout-aware extractor with normalized region evidence."""

    name = "layout_rules"
    cost_per_page_usd = 0.0002

    def extract(
        self,
        document_id: str,
        document_type: DocumentType,
        parsed: ParsedDocument,
        page_images: list[bytes] | None = None,
    ) -> ExtractionOutput:
        _ = document_id, page_images
        if document_type == DocumentType.INVOICE:
            return extract_invoice_from_layout(parsed)
        if document_type == DocumentType.PURCHASE_ORDER:
            return extract_purchase_order_from_layout(parsed)
        if document_type == DocumentType.RECEIPT:
            return extract_receipt_from_layout(parsed)
        return ExtractionOutput(
            document_type=DocumentType.UNKNOWN,
            backend_name=self.name,
            model_confidence=0.0,
            warnings=["Unknown document type; routed for human review."],
        )


class SimpleTextExtractor:
    """Fast plain-text regex baseline ignoring column/table geometry."""

    name = "simple_text"
    cost_per_page_usd = 0.0001

    def extract(
        self,
        document_id: str,
        document_type: DocumentType,
        parsed: ParsedDocument,
        page_images: list[bytes] | None = None,
    ) -> ExtractionOutput:
        _ = document_id, page_images
        if document_type == DocumentType.INVOICE:
            return extract_invoice_simple_text(parsed)
        if document_type == DocumentType.PURCHASE_ORDER:
            out = extract_purchase_order_from_layout(parsed)
            out.backend_name = self.name
            out.line_items = []
            return out
        if document_type == DocumentType.RECEIPT:
            out = extract_receipt_from_layout(parsed)
            out.backend_name = self.name
            return out
        return ExtractionOutput(
            document_type=DocumentType.UNKNOWN,
            backend_name=self.name,
            model_confidence=0.0,
            warnings=["Unknown document type."],
        )


class ExternalVLMExtractor:
    """Optional OpenAI-compatible vision-language extractor (no vendor lock-in).

    Requires DOCUFOUNDRY_VLM_ENDPOINT_URL, DOCUFOUNDRY_VLM_MODEL, and optionally
    DOCUFOUNDRY_VLM_API_KEY. Maps timeouts and 429/5xx responses to retryable
    ProviderBackendError instances.
    """

    name = "external_vlm"
    cost_per_page_usd = 0.015

    def __init__(self, config: ExtractionConfig) -> None:
        self.endpoint_url = config.vlm_endpoint_url
        self.model = config.vlm_model
        self.api_key = config.vlm_api_key
        self.timeout_seconds = config.vlm_timeout_seconds

    def extract(
        self,
        document_id: str,
        document_type: DocumentType,
        parsed: ParsedDocument,
        page_images: list[bytes] | None = None,
    ) -> ExtractionOutput:
        _ = document_id
        if not self.endpoint_url or not self.model:
            raise ProviderBackendError(
                category="PROVIDER_NOT_CONFIGURED",
                message="External VLM endpoint/model not configured via environment variables.",
                retryable=False,
            )

        content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"Extract structured fields as strict JSON for document_type={document_type.value}. "
                    f"Return keys: fields (object), line_items (array). OCR text hint:\n{parsed.full_text[:4000]}"
                ),
            }
        ]
        for img_bytes in (page_images or [])[:4]:
            encoded = base64.b64encode(img_bytes).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{encoded}"},
                }
            )

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
            "temperature": 0.0,
        }

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(self.endpoint_url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderBackendError("MODEL_TIMEOUT", str(exc), retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ProviderBackendError("PROVIDER_FAILURE", str(exc), retryable=True) from exc

        if resp.status_code in {429, 502, 503, 504}:
            raise ProviderBackendError(
                "PROVIDER_FAILURE",
                f"Transient provider status {resp.status_code}",
                retryable=True,
            )
        if resp.status_code >= 400:
            raise ProviderBackendError(
                "PROVIDER_FAILURE",
                f"Provider returned status {resp.status_code}: {resp.text[:200]}",
                retryable=False,
            )

        body = resp.json()
        raw_content = body["choices"][0]["message"]["content"]
        parsed_json = json.loads(raw_content)
        tokens = int(body.get("usage", {}).get("total_tokens", 0))
        return ExtractionOutput(
            document_type=document_type,
            backend_name=self.name,
            fields=parsed_json.get("fields", {}),
            line_items=parsed_json.get("line_items", []),
            evidence=[],
            model_confidence=0.88,
            estimated_cost_usd=round(self.cost_per_page_usd * max(len(page_images or []), 1), 6),
            tokens_used=tokens,
        )


def build_extractor(name: str, config: ExtractionConfig | None = None) -> ExtractorBackend:
    """Factory selecting an extraction backend by configuration name."""
    if name == "simple_text":
        return SimpleTextExtractor()
    if name == "external_vlm":
        return ExternalVLMExtractor(config or ExtractionConfig())
    return LayoutRulesExtractor()
