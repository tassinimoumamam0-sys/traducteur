"""Routes HTTP de l'API Traducteur Fidèle FR."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import PurePath
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import ValidationError

from app.config import Settings
from app.core.storage import job_paths, remove_job_files, source_extension
from app.core.store import JobStore
from app.formats.registry import SUPPORTED_EXTENSIONS
from app.models import (
    JobOptions,
    JobProgress,
    JobState,
    JobStatus,
    JobSummary,
    SourcePreview,
)
from app.services.queue import JobConflictError, JobManager, JobNotFoundError

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Utilitaires
# ---------------------------------------------------------------------------


def _sanitize_filename(raw: str | None) -> str:
    name = (raw or "").replace("\\", "/").split("/")[-1].strip()
    name = "".join(ch for ch in name if ord(ch) >= 32 and ch not in '<>:"|?*')
    name = name.lstrip(".").strip()
    if len(name) > 180:
        suffix = PurePath(name).suffix[:16]
        name = name[: max(1, 180 - len(suffix))] + suffix
    return name


def _validation_message(exc: ValidationError) -> str:
    replacements = {
        "Field required": "champ obligatoire",
        "Input should be a valid string": "texte attendu",
        "String should have at least 1 character": "ne peut pas être vide",
        "Input should be a valid boolean": "booléen attendu",
        "Input should be a valid list": "liste attendue",
        "Input should be a valid dictionary or instance of GlossaryEntry": "entrée de glossaire invalide",
        "Extra inputs are not permitted": "champ non autorisé",
        "Invalid JSON": "JSON invalide",
    }
    parts: list[str] = []
    for error in exc.errors()[:6]:
        location = ".".join(str(item) for item in error.get("loc", ()) if item != "__root__")
        message = str(error.get("msg", "valeur invalide"))
        message = replacements.get(message, message)
        parts.append(f"{location} : {message}" if location else message)
    return "Options invalides — " + " ; ".join(parts) if parts else "Options invalides."


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _store(request: Request) -> JobStore:
    return request.app.state.store


def _manager(request: Request) -> JobManager:
    return request.app.state.manager


def _require_state(request: Request, job_id: str) -> JobState:
    state = _store(request).get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Tâche introuvable (identifiant inconnu ou expiré).")
    return state


# ---------------------------------------------------------------------------
# Santé et configuration
# ---------------------------------------------------------------------------


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    settings = _settings(request)
    return {
        "status": "ok",
        "app": "Traducteur Fidèle FR",
        "version": settings.app_version,
        "time": time.time(),
    }


@router.get("/config")
async def get_config(request: Request) -> dict[str, Any]:
    settings = _settings(request)
    providers = await request.app.state.providers.describe_all()
    formats = request.app.state.formats
    return {
        "app_name": "Traducteur Fidèle FR",
        "version": settings.app_version,
        "formats": formats.describe(),
        "supported_extensions": list(SUPPORTED_EXTENSIONS),
        "providers": [descriptor.public_dict() for descriptor in providers],
        "default_provider": settings.default_provider,
        "auto_order": list(settings.auto_order),
        "target_lang": "fr",
        "chunk_max_chars": settings.chunk_max_chars,
        "retention_hours": settings.retention_hours,
        "ocr_enabled": settings.ocr_enabled,
        "limits": {"words": None, "pages": None, "files": None, "bytes": None},
        "privacy": (
            "Les clés API restent exclusivement côté serveur. Le navigateur n'envoie "
            "que le document et les options de traduction ; aucune clé n'est exposée."
        ),
    }


# ---------------------------------------------------------------------------
# Tâches : création, lecture, liste
# ---------------------------------------------------------------------------


@router.post("/jobs", status_code=status.HTTP_202_ACCEPTED, response_model=JobState)
async def create_job(
    request: Request,
    file: UploadFile = File(...),
    options: str | None = Form(default=None),
) -> JobState:
    settings = _settings(request)
    store = _store(request)
    manager = _manager(request)
    formats = request.app.state.formats
    providers = request.app.state.providers

    if options:
        try:
            job_options = JobOptions.model_validate_json(options)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=_validation_message(exc)) from exc
    else:
        job_options = JobOptions()

    if job_options.provider != "auto" and job_options.provider not in providers.ids():
        raise HTTPException(
            status_code=422,
            detail=(
                f"Fournisseur demandé inconnu ou non configuré : « {job_options.provider} ». "
                f"Disponibles : {', '.join(providers.ids())}."
            ),
        )

    display_name = _sanitize_filename(file.filename)
    if not display_name:
        raise HTTPException(status_code=400, detail="Le fichier ne possède pas de nom exploitable.")
    if "." not in display_name:
        raise HTTPException(
            status_code=400,
            detail=(
                "Le fichier doit avoir une extension pour identifier son format. "
                f"Extensions acceptées : {', '.join(SUPPORTED_EXTENSIONS)}."
            ),
        )

    # Lève UnsupportedFormatError (→ HTTP 415 via le gestionnaire d'exceptions).
    engine = formats.for_filename(display_name)

    job_id = uuid.uuid4().hex
    paths = job_paths(settings, job_id)
    paths.ensure()
    source_path = paths.source_path(source_extension(display_name))
    size_bytes = 0
    created = False
    try:
        with open(source_path, "wb") as target:
            while True:
                block = await file.read(settings.upload_read_chunk_bytes)
                if not block:
                    break
                target.write(block)
                size_bytes += len(block)
        if size_bytes == 0:
            raise HTTPException(status_code=400, detail="Le fichier téléversé est vide.")
        now = time.time()
        state = JobState(
            id=job_id,
            filename=display_name,
            format=engine.format_id,
            media_type=engine.media_type,
            size_bytes=size_bytes,
            created_at=now,
            updated_at=now,
            status=JobStatus.queued,
            options=job_options,
            provider_requested=job_options.provider,
            progress=JobProgress(percent=0.0, message="En file d'attente…"),
        )
        store.create(state)
        created = True
        manager.enqueue(job_id)
        return state
    except HTTPException:
        if created:
            store.delete(job_id)
        remove_job_files(settings, job_id)
        raise
    except Exception as exc:
        if created:
            store.delete(job_id)
        remove_job_files(settings, job_id)
        raise HTTPException(
            status_code=500,
            detail=f"Impossible d'enregistrer le fichier téléversé : {exc}",
        ) from exc
    finally:
        await file.close()


@router.get("/jobs", response_model=list[JobSummary])
async def list_jobs(request: Request, limit: int = Query(default=30, ge=1, le=100)) -> list[JobSummary]:
    states = _store(request).list_recent(limit=limit)
    return [
        JobSummary(
            id=state.id,
            filename=state.filename,
            format=state.format,
            size_bytes=state.size_bytes,
            status=state.status,
            created_at=state.created_at,
            updated_at=state.updated_at,
            percent=state.progress.percent,
            provider_used_label=state.provider_used_label,
        )
        for state in states
    ]


@router.get("/jobs/{job_id}", response_model=JobState)
async def get_job(job_id: str, request: Request) -> JobState:
    return _require_state(request, job_id)


@router.get("/jobs/{job_id}/preview", response_model=SourcePreview)
async def get_job_preview(job_id: str, request: Request) -> SourcePreview:
    state = _require_state(request, job_id)
    if state.preview is None:
        raise HTTPException(
            status_code=409,
            detail="L'aperçu du document source n'est pas encore disponible.",
        )
    return state.preview


# ---------------------------------------------------------------------------
# Progression temps réel (Server-Sent Events)
# ---------------------------------------------------------------------------


def _sse(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request) -> StreamingResponse:
    store = _store(request)
    if store.get(job_id) is None:
        raise HTTPException(status_code=404, detail="Tâche introuvable.")

    async def stream():
        last_payload: str | None = None
        last_sent = time.monotonic()
        heartbeat_seconds = 15.0
        poll_seconds = 0.3
        while True:
            state = store.get(job_id)
            if state is None:
                yield _sse("error", json.dumps({"detail": "Tâche supprimée."}))
                return
            payload = state.model_dump_json()
            if payload != last_payload:
                last_payload = payload
                last_sent = time.monotonic()
                yield _sse("state", payload)
                if state.status.terminal:
                    yield _sse("done", json.dumps({"id": state.id, "status": state.status.value}))
                    return
            elif time.monotonic() - last_sent >= heartbeat_seconds:
                last_sent = time.monotonic()
                yield ": ping\n\n"
            await asyncio.sleep(poll_seconds)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ---------------------------------------------------------------------------
# Téléchargement
# ---------------------------------------------------------------------------


@router.get("/jobs/{job_id}/download")
async def download_job(job_id: str, request: Request) -> FileResponse:
    settings = _settings(request)
    state = _require_state(request, job_id)
    if state.status != JobStatus.completed or not state.output_filename:
        raise HTTPException(
            status_code=409,
            detail="Le document français n'est pas encore disponible pour cette tâche.",
        )
    engine = request.app.state.formats.by_id(state.format)
    output_path = job_paths(settings, job_id).output_dir / state.output_filename
    if not output_path.is_file():
        raise HTTPException(
            status_code=410,
            detail="Le fichier de sortie n'est plus disponible (nettoyé ou expiré).",
        )
    headers = {
        "Cache-Control": "no-store",
        "X-Integrity-Verified": "true" if (state.integrity and state.integrity.verified) else "false",
    }
    return FileResponse(
        output_path,
        media_type=engine.media_type,
        filename=state.output_filename,
        headers=headers,
    )


# ---------------------------------------------------------------------------
# Actions : annulation, reprise, suppression
# ---------------------------------------------------------------------------


@router.post("/jobs/{job_id}/cancel", response_model=JobState)
async def cancel_job(job_id: str, request: Request) -> JobState:
    state = _require_state(request, job_id)
    if state.status == JobStatus.completed:
        raise HTTPException(status_code=409, detail="La traduction est déjà terminée : rien à annuler.")
    if state.status in (JobStatus.failed, JobStatus.cancelled):
        return state
    updated = await _manager(request).cancel(job_id)
    return updated or _require_state(request, job_id)


@router.post("/jobs/{job_id}/resume", status_code=status.HTTP_202_ACCEPTED, response_model=JobState)
async def resume_job(job_id: str, request: Request) -> JobState:
    try:
        return await _manager(request).resume(job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Tâche introuvable.") from exc
    except JobConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(job_id: str, request: Request) -> Response:
    try:
        deleted = await _manager(request).delete(job_id)
    except JobConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Tâche introuvable.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
