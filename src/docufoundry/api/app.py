"""FastAPI application factory serving REST endpoints and minimal Review UI."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from docufoundry.api.routes import router
from docufoundry.config import AppConfig, load_config
from docufoundry.storage.metadata_store import MetadataStore
from docufoundry.storage.object_store import build_object_store

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(config: AppConfig | None = None, config_path: str | None = None) -> FastAPI:
    cfg = config or load_config(config_path)
    app = FastAPI(
        title="DocuFoundry",
        version=cfg.pipeline_version,
        description="Multimodal document intelligence, evidence extraction, and human review API.",
    )
    app.state.config = cfg
    app.state.object_store = build_object_store(cfg.storage)
    app.state.metadata_store = MetadataStore(cfg.metadata.db_path)

    app.include_router(router)

    @app.get("/", include_in_schema=False)
    def review_ui():
        return FileResponse(STATIC_DIR / "index.html")

    return app
