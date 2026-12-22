"""Storage adapters for immutable binary artifacts and structured metadata."""

from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import (
    LocalObjectStore,
    ObjectStore,
    S3ObjectStore,
    build_object_store,
)

__all__ = [
    "LocalObjectStore",
    "MetadataStore",
    "ObjectStore",
    "S3ObjectStore",
    "build_object_store",
]
