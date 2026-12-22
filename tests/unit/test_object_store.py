"""Unit tests for LocalObjectStore safety and round-trip persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from docufoundry.storage.object_store import LocalObjectStore


def test_put_get_exists_roundtrip(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path / "objects")
    key = "raw/doc_abc/original.pdf"
    payload = b"%PDF-1.4\nhello world"

    uri = store.put_bytes(key, payload, content_type="application/pdf")

    assert uri.startswith("file://")
    assert store.exists(key)
    assert store.get_bytes(key) == payload


def test_get_missing_raises(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path / "objects")
    with pytest.raises(FileNotFoundError):
        store.get_bytes("raw/missing/original.pdf")


@pytest.mark.parametrize("bad_key", ["", "../escape.pdf", "raw/../../etc/passwd"])
def test_rejects_path_traversal_keys(tmp_path: Path, bad_key: str) -> None:
    store = LocalObjectStore(tmp_path / "objects")
    with pytest.raises(ValueError):
        store.put_bytes(bad_key, b"data")
