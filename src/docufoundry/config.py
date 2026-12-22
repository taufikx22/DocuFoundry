"""Typed configuration loader supporting YAML config files and env overrides."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class S3Config(BaseModel):
    endpoint_url: str | None = "http://localhost:9000"
    bucket: str = "docufoundry"
    region: str = "us-east-1"
    access_key: str | None = None
    secret_key: str | None = None


class StorageConfig(BaseModel):
    backend: Literal["local", "s3"] = "local"
    local_dir: Path = Path("data/.object_store")
    s3: S3Config = Field(default_factory=S3Config)


class MetadataConfig(BaseModel):
    db_path: Path = Path("data/docufoundry.db")


class IngestionConfig(BaseModel):
    max_file_size_mb: int = 50
    allowed_content_types: list[str] = Field(
        default_factory=lambda: ["application/pdf", "image/png", "image/jpeg"]
    )


class ParsingConfig(BaseModel):
    default_parser: str = "pymupdf"
    min_chars_for_digital_page: int = 40
    render_dpi: int = 144


class RoutingConfig(BaseModel):
    enable_multimodal_fallback: bool = True
    classifier_confidence_threshold: float = 0.85
    field_confidence_threshold: float = 0.80
    overall_confidence_threshold: float = 0.85
    arithmetic_tolerance: float = 0.02


class ExtractionConfig(BaseModel):
    default_backend: Literal["layout_rules", "simple_text", "external_vlm"] = "layout_rules"
    vlm_endpoint_url: str | None = None
    vlm_model: str | None = None
    vlm_api_key: str | None = None
    vlm_timeout_seconds: float = 30.0


class WorkerConfig(BaseModel):
    max_attempts: int = 3
    base_backoff_seconds: float = 0.5
    poll_interval_seconds: float = 0.5


class AppConfig(BaseModel):
    environment: str = "local"
    pipeline_version: str = "0.2.0"
    storage: StorageConfig = Field(default_factory=StorageConfig)
    metadata: MetadataConfig = Field(default_factory=MetadataConfig)
    ingestion: IngestionConfig = Field(default_factory=IngestionConfig)
    parsing: ParsingConfig = Field(default_factory=ParsingConfig)
    routing: RoutingConfig = Field(default_factory=RoutingConfig)
    extraction: ExtractionConfig = Field(default_factory=ExtractionConfig)
    worker: WorkerConfig = Field(default_factory=WorkerConfig)


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load configuration from YAML (if present) and apply environment overrides."""
    raw: dict[str, object] = {}
    path = Path(config_path) if config_path else Path("configs/local.yaml")
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            raw = loaded

    cfg = AppConfig.model_validate(raw)

    # Storage & metadata overrides
    if backend := os.getenv("DOCUFOUNDRY_STORAGE_BACKEND"):
        cfg.storage.backend = backend  # type: ignore[assignment]
    if local_dir := os.getenv("DOCUFOUNDRY_LOCAL_STORAGE_DIR"):
        cfg.storage.local_dir = Path(local_dir)
    if db_path := os.getenv("DOCUFOUNDRY_METADATA_DB_PATH"):
        cfg.metadata.db_path = Path(db_path)
    if endpoint := os.getenv("DOCUFOUNDRY_S3_ENDPOINT_URL"):
        cfg.storage.s3.endpoint_url = endpoint
    if bucket := os.getenv("DOCUFOUNDRY_S3_BUCKET"):
        cfg.storage.s3.bucket = bucket
    if region := os.getenv("DOCUFOUNDRY_S3_REGION"):
        cfg.storage.s3.region = region
    if access_key := os.getenv("DOCUFOUNDRY_S3_ACCESS_KEY"):
        cfg.storage.s3.access_key = access_key
    if secret_key := os.getenv("DOCUFOUNDRY_S3_SECRET_KEY"):
        cfg.storage.s3.secret_key = secret_key

    # Optional VLM provider overrides
    if vlm_url := os.getenv("DOCUFOUNDRY_VLM_ENDPOINT_URL"):
        cfg.extraction.vlm_endpoint_url = vlm_url
    if vlm_model := os.getenv("DOCUFOUNDRY_VLM_MODEL"):
        cfg.extraction.vlm_model = vlm_model
    if vlm_key := os.getenv("DOCUFOUNDRY_VLM_API_KEY"):
        cfg.extraction.vlm_api_key = vlm_key
    if default_backend := os.getenv("DOCUFOUNDRY_EXTRACTION_BACKEND"):
        cfg.extraction.default_backend = default_backend  # type: ignore[assignment]

    return cfg
