"""Export reviewer corrections as golden JSONL feedback records (Section 37)."""

from __future__ import annotations

import json
from pathlib import Path

from docufoundry.storage.metadata_store import MetadataStore


def export_feedback_jsonl(metadata_store: MetadataStore, output_path: str | Path) -> int:
    decisions = metadata_store.list_review_decisions()
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as f:
        for row in decisions:
            f.write(json.dumps(row) + "\n")
    return len(decisions)
