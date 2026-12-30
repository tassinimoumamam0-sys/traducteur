"""Application FastAPI « Traducteur Fidèle FR »."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.config import Settings, get_settings
from app.core.store import JobStore
from app.formats.base import FormatError, UnsupportedFormatError
from app.formats.registry import FormatRegistry
from app.providers.registry import ProviderRegistry
from app.services.queue import JobManager

logger = logging.getLogger("traducteur_fidele")


def _readable_validation_error(exc: RequestValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors()[:6]:
        location = ".".join(str(item) for item in error.get("loc", ()) if item not in {"body", "query", "path"})
        message = str(error.get("msg", "valeur invalide"))
        if message == "Field required":
            message = "champ obligatoire"
        parts.append(f"{location} : {message}" if location else message)
    return "Requête invalide — " + " ; ".join(parts) if parts else "Requête invalide."


def create_app(
    settings: Settings | None = None,
    providers: ProviderRegistry | None = None,
    formats: FormatRegistry | None = None,
) -> FastAPI:
    app_settings = settings or get_settings()
    app_settings.ensure_directories()
    format_registry = formats or FormatRegistry()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = JobStore(app_settings.data_dir / "jobs.sqlite3")
        provider_registry = providers or ProviderRegistry(app_settings)
        manager = JobManager(app_settings, store, provider_registry, format_registry)
        app.state.settings = app_settings
        app.state.formats = format_registry
        app.state.store = store
        app.state.providers = provider_registry
        app.state.manager = manager
        await manager.start()
        try:
            yield
        finally:
            await manager.stop()
            if providers is None:
                await provider_registry.aclose()
            store.close()

    app = FastAPI(
        title="Traducteur Fidèle FR — API",
        description=(
            "API de traduction fidèle vers le français : téléversement sans plafond de taille, "
            "traitement par lots avec reprise, reconstruction du format d'origine et "
            "vérification d'intégrité des images et ressources."
        ),
        version=app_settings.app_version,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    origins = app_settings.cors_origins or ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-Integrity-Verified"],
    )

    @app.exception_handler(FormatError)
    async def _format_error_handler(_request: Request, exc: FormatError) -> JSONResponse:
        status_code = 415 if isinstance(exc, UnsupportedFormatError) else 400
        return JSONResponse(status_code=status_code, content={"detail": exc.message, "code": exc.code})

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": _readable_validation_error(exc)})

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, Any]:
        return {
            "app": "Traducteur Fidèle FR — API",
            "version": app_settings.app_version,
            "docs": "/api/docs",
            "health": "/api/health",
        }

    app.include_router(router)
    return app


app = create_app()
