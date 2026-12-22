"""Pipeline tracing helper persisting spans to MetadataStore (Section 32)."""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from docufoundry.storage.metadata_store import MetadataStore


class PipelineTracer:
    """Records stage-level trace spans with duration and non-PII attributes."""

    def __init__(self, metadata_store: MetadataStore, document_id: str, trace_id: str | None = None) -> None:
        self.metadata_store = metadata_store
        self.document_id = document_id
        self.trace_id = trace_id or uuid.uuid4().hex

    @contextmanager
    def span(self, stage: str, attributes: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
        attrs: dict[str, Any] = dict(attributes or {})
        start = time.perf_counter()
        status = "OK"
        try:
            yield attrs
        except Exception as exc:
            status = "ERROR"
            attrs["error_type"] = type(exc).__name__
            raise
        finally:
            duration_ms = int((time.perf_counter() - start) * 1000)
            self.metadata_store.record_trace_span(
                trace_id=self.trace_id,
                document_id=self.document_id,
                stage=stage,
                duration_ms=duration_ms,
                status=status,
                attributes=attrs,
            )
