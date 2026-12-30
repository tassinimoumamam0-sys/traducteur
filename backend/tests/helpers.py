"""Utilitaires partagés par les tests (faux fournisseur, exécution de moteur, tâches)."""

from __future__ import annotations

import asyncio
import inspect
import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Sequence

from app.config import Settings
from app.core.chunking import Segment
from app.core.storage import job_paths, source_extension
from app.core.store import JobStore
from app.formats.base import ExtractContext, FormatEngine, RebuildContext, SegmentSink
from app.formats.registry import registry as format_registry
from app.models import (
    JobOptions,
    JobProgress,
    JobState,
    JobStatus,
    ProviderDescriptor,
)
from app.providers.base import (
    ProviderCallOptions,
    TranslationProvider,
    TranslationProviderError,
)
from app.providers.demo import _translate_plain as demo_translate
from app.providers.registry import ProviderRegistry


class FakeProvider(TranslationProvider):
    """Fournisseur scriptable pour les tests.

    `handler(provider, units, options)` peut être synchrone ou asynchrone. Par
    défaut, chaque fragment est préfixé de « FR: ».
    """

    def __init__(
        self,
        provider_id: str = "fake",
        *,
        handler: Callable[["FakeProvider", list[Any], ProviderCallOptions], Any] | None = None,
        is_demo: bool = False,
        label: str = "Faux fournisseur",
    ) -> None:
        super().__init__(
            ProviderDescriptor(
                id=provider_id,
                label=label,
                description="Fournisseur déterministe utilisé par la suite de tests.",
                kind="test",
                is_local=True,
                requires_key=False,
                is_demo=is_demo,
            )
        )
        self.handler = handler
        self.calls: list[list[Any]] = []
        self.call_args: list[ProviderCallOptions] = []
        self.closed = False

    async def translate(self, units, options):  # type: ignore[override]
        items = list(units)
        self.calls.append(items)
        self.call_args.append(options)
        if self.handler is not None:
            result = self.handler(self, items, options)
            if inspect.isawaitable(result):
                result = await result
            return result
        return {unit.id: f"FR:{unit.text}" for unit in items}

    async def aclose(self) -> None:
        self.closed = True


def make_registry(settings: Settings, *providers: TranslationProvider) -> ProviderRegistry:
    registry = ProviderRegistry(settings)
    for provider in providers:
        registry.register(provider)
    return registry


def make_state(
    *,
    filename: str,
    size_bytes: int,
    options: JobOptions,
    job_id: str | None = None,
) -> JobState:
    engine = format_registry.for_filename(filename)
    now = time.time()
    return JobState(
        id=job_id or uuid.uuid4().hex,
        filename=filename,
        format=engine.format_id,
        media_type=engine.media_type,
        size_bytes=size_bytes,
        created_at=now,
        updated_at=now,
        status=JobStatus.queued,
        options=options,
        provider_requested=options.provider,
        progress=JobProgress(percent=0.0, message="En file d'attente…"),
    )


async def submit_job(
    settings: Settings,
    store: JobStore,
    manager: Any,
    filename: str,
    data: bytes,
    options: JobOptions | None = None,
) -> JobState:
    options = options or JobOptions(provider="fake")
    state = make_state(filename=filename, size_bytes=len(data), options=options)
    paths = job_paths(settings, state.id)
    paths.ensure()
    paths.source_path(source_extension(filename)).write_bytes(data)
    store.create(state)
    manager.enqueue(state.id)
    return state


async def wait_terminal(store: JobStore, job_id: str, timeout: float = 20.0) -> JobState:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = store.get(job_id)
        if state is None:
            raise AssertionError("La tâche a disparu du magasin.")
        if state.status.terminal:
            return state
        await asyncio.sleep(0.02)
    raise AssertionError(f"La tâche {job_id} n'a pas atteint un état terminal : {store.get(job_id)}")


def wait_terminal_sync(client, job_id: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict | None = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in {"completed", "failed", "cancelled"}:
            return last
        time.sleep(0.03)
    raise AssertionError(f"La tâche {job_id} n'a pas abouti : {last}")


def run_engine(
    engine: FormatEngine,
    source: Path,
    work_dir: Path,
    output_path: Path,
    settings: Settings,
    *,
    translate: Callable[[str], str] | None = None,
    source_name: str | None = None,
    source_lang: str = "auto",
):
    """Extrait, traduit (lexique de démo par défaut), reconstruit et retourne tout."""
    work_dir.mkdir(parents=True, exist_ok=True)
    sink = SegmentSink(work_dir / "segments.jsonl")
    ctx = ExtractContext(
        source_path=source,
        work_dir=work_dir,
        source_name=source_name or source.name,
        settings=settings,
        sink=sink,
        source_lang=source_lang,
    )
    try:
        extract_result = engine.extract(ctx)
    finally:
        sink.close()

    segments: list[Segment] = []
    for line in (work_dir / "segments.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        data = json.loads(line)
        segments.append(
            Segment(
                id=data["id"],
                text=data["text"],
                locator=data.get("locator") or {},
                label=data.get("label"),
                page=data.get("page"),
                chapter=data.get("chapter"),
                chapter_title=data.get("chapter_title"),
                kind=data.get("kind", "text"),
            )
        )

    tr = translate or demo_translate
    translations = {segment.id: tr(segment.text) for segment in segments}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rebuild_ctx = RebuildContext(
        source_path=source,
        work_dir=work_dir,
        output_path=output_path,
        source_name=source_name or source.name,
        settings=settings,
        translations=translations,
    )
    rebuild_result = engine.rebuild(rebuild_ctx)
    return extract_result, segments, rebuild_result, output_path


class BlockingProvider(FakeProvider):
    """Fournisseur qui bloque jusqu'à autorisation (tests d'annulation/file)."""

    def __init__(self, provider_id: str = "fake") -> None:
        self.started: asyncio.Event | None = None
        self.release: asyncio.Event | None = None
        self.call_count = 0
        super().__init__(provider_id=provider_id, handler=self._handle)

    def arm(self, started: asyncio.Event, release: asyncio.Event) -> None:
        self.started = started
        self.release = release

    async def _handle(self, provider, units, options):
        self.call_count += 1
        if self.started is not None:
            self.started.set()
        if self.release is not None:
            await self.release.wait()
        return {unit.id: f"FR:{unit.text}" for unit in units}


def sequence_handler(behaviors: Sequence[Callable]):
    """Handler qui applique les comportements dans l'ordre (puis le dernier)."""
    counter = {"n": 0}

    def handler(provider: FakeProvider, units, options):
        index = min(counter["n"], len(behaviors) - 1)
        counter["n"] += 1
        behavior = behaviors[index]
        if behavior is None:
            return {unit.id: f"FR:{unit.text}" for unit in units}
        return behavior(provider, units, options)

    return handler


def retryable_error(message: str = "Service momentanément indisponible"):
    return TranslationProviderError(message, retryable=True, code="temporary")


def fatal_error(message: str = "Clé refusée", code: str = "auth"):
    return TranslationProviderError(message, retryable=False, code=code)
