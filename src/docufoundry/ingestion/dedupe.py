"""Exact SHA-256 deduplication lookup.

Note (Section 12): Exact hashing detects byte-identical uploads only. Different
scans of the same physical document produce different hashes and require semantic
deduplication later.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from docufoundry.ingestion.metadata import DocumentRecord

if TYPE_CHECKING:
    from docufoundry.storage.metadata_store import MetadataStore


def find_exact_duplicate(metadata_store: MetadataStore, sha256: str) -> DocumentRecord | None:
    """Return an existing DocumentRecord if the exact SHA-256 already exists."""
    return metadata_store.get_by_sha256(sha256)
