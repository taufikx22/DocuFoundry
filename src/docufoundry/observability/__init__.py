"""Observability primitives: PII-safe structured logging, tracing, and Prometheus metrics."""

from docufoundry.observability.logging import get_logger
from docufoundry.observability.metrics import METRICS, MetricsRegistry
from docufoundry.observability.tracing import PipelineTracer

__all__ = ["METRICS", "MetricsRegistry", "PipelineTracer", "get_logger"]
