"""Document type classification taxonomy and models."""

from docufoundry.classification.base import ClassificationResult, DocumentType
from docufoundry.classification.classifier import classify_document

__all__ = ["ClassificationResult", "DocumentType", "classify_document"]
