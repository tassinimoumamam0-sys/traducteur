"""Orchestrateur de traduction : extraction → lots → traduction → réassemblage → reconstruction.

Toutes les étapes sont sans perte :
- le texte extrait est écrit dans `segments.jsonl`, puis découpé en lots JSONL
  avec offsets (aucune limite de taille de document) ;
- chaque lot traduit est mis en cache atomiquement dans
  `work/translated/chunk-XXXXXX.json` : une reprise ne retraduit jamais un lot
  déjà terminé ;
- un lot dont la sortie est incomplète, vide ou dont un jeton protégé a été
  perdu/dupliqué est rejoué ; après épuisement des tentatives, il est scindé en
  sous-lots plus petits avant d'échouer ;
- le réassemblage vérifie qu'aucun fragment ni segment ne manque ;
- la reconstruction s'appuie sur un rapport d'intégrité (images/assets) fourni
  par le moteur du format.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from app.config import Settings
from app.core.chunking import (
    Chunk,
    ChunkIndex,
    ChunkIntegrityError,
    Piece,
    Segment,
    iter_chunks_jsonl,
    read_chunk,
    reassemble_segments,
    write_chunks_jsonl,
)
from app.core.storage import JobPaths, output_filename_for, source_extension
from app.core.textguard import ProtectedText, TextIntegrityError, protect_text, restore_text
from app.formats.base import (
    ExtractionError,
    ExtractContext,
    ExtractResult,
    FormatEngine,
    FormatError,
    RebuildContext,
    RebuildError,
    SegmentSink,
)
from app.formats.registry import FormatRegistry
from app.formats.registry import registry as default_format_registry
from app.models import JobState, JobStatus, SourcePreview
from app.providers.base import (
    ProviderCallOptions,
    TranslationProvider,
    TranslationProviderError,
    TranslationUnit,
)

logger = logging.getLogger("traducteur_fidele.translator")


class JobCancelled(Exception):
    """La tâche a été annulée par l'utilisateur."""


class JobFailure(Exception):
    """Échec métier avec message utilisateur et code stable."""

    def __init__(self, message: str, *, code: str = "job_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class _BatchExhausted(Exception):
    """Lot épuisé après plusieurs tentatives (candidat au découpage en sous-lots)."""

    def __init__(self, message: str, *, code: str = "provider_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


# ---------------------------------------------------------------------------
# Utilitaires disque / cache
# ---------------------------------------------------------------------------


def _merge_unique(existing: Sequence[str], extra: Sequence[str]) -> list[str]:
    merged = list(existing)
    for item in extra:
        if item and item not in merged:
            merged.append(item)
    return merged


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load_chunk_cache(cache_path: Path, expected_ids: set[str]) -> dict[str, str] | None:
    """Retourne les traductions du lot si le cache est complet et valide, sinon None."""
    if not cache_path.is_file():
        return None
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    pieces = data.get("pieces")
    if not isinstance(pieces, dict) or set(pieces.keys()) != expected_ids:
        return None
    result: dict[str, str] = {}
    for key, value in pieces.items():
        if not isinstance(value, str) or not value.strip():
            return None
        result[key] = value
    return result


def load_segments(segments_path: Path) -> Iterator[Segment]:
    with open(segments_path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            data = json.loads(line)
            yield Segment(
                id=str(data["id"]),
                text=str(data["text"]),
                locator=data.get("locator") or {},
                label=data.get("label"),
                page=data.get("page"),
                chapter=data.get("chapter"),
                chapter_title=data.get("chapter_title"),
                kind=data.get("kind", "text"),
            )


# ---------------------------------------------------------------------------
# Exécuteur d'une tâche
# ---------------------------------------------------------------------------


class TranslationRunner:
    """Exécute une tâche complète en mettant à jour `JobState` au fil de l'eau."""

    def __init__(
        self,
        *,
        settings: Settings,
        providers: Any,
        formats: FormatRegistry | None,
        state: JobState,
        paths: JobPaths,
        on_update: Callable[[], None] | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        self.settings = settings
        self.providers = providers
        self.formats = formats or default_format_registry
        self.state = state
        self.paths = paths
        self.on_update = on_update
        self._cancel_event = cancel_event or asyncio.Event()
        self._provider: TranslationProvider | None = None
        self._index: ChunkIndex | None = None
        self._phase_start = 0.0
        self._provider_calls = 0

    # -- annulation / persistance -----------------------------------------

    def request_cancel(self) -> None:
        self._cancel_event.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def _check_cancel(self) -> None:
        if self._cancel_event.is_set():
            raise JobCancelled()

    def _touch(self) -> None:
        self.state.updated_at = time.time()
        if self.on_update is not None:
            self.on_update()

    # -- point d'entrée -----------------------------------------------------

    async def run(self) -> None:
        self._check_cancel()
        await self._resolve_provider()
        engine = self.formats.by_id(self.state.format)
        extract_result = await self._extract(engine)
        self._check_cancel()
        await self._build_chunks(extract_result)
        self._check_cancel()
        await self._translate_all()
        self._check_cancel()
        await self._rebuild(engine)

    # -- 1. fournisseur -----------------------------------------------------

    async def _resolve_provider(self) -> None:
        state = self.state
        options = state.options
        try:
            provider = await self.providers.resolve(options.provider)
        except TranslationProviderError as exc:
            raise JobFailure(exc.message, code=exc.code or "provider_error") from exc
        except Exception as exc:  # pragma: no cover - défensif
            raise JobFailure(
                f"Impossible de sélectionner un moteur de traduction : {exc}",
                code="provider_error",
            ) from exc
        self._provider = provider
        descriptor = provider.descriptor
        state.provider_requested = options.provider
        state.provider_used = descriptor.id
        state.provider_used_label = descriptor.label
        state.provider_is_demo = bool(descriptor.is_demo)
        if descriptor.is_demo:
            warning = (
                "Mode démonstration hors-ligne : le lexique anglais-français intégré ne produit pas "
                "une traduction professionnelle. Configurez Ollama, LibreTranslate, OpenAI/DeepL (BYOK) "
                "ou un endpoint compatible OpenAI pour un document réel."
            )
            state.warnings = _merge_unique(state.warnings, [warning])
        self._touch()

    def _provider_options(self) -> ProviderCallOptions:
        options = self.state.options
        return ProviderCallOptions(
            source_lang=options.source_lang,
            target_lang=options.target_lang,
            preserve_names=options.preserve_names,
            preserve_codes=options.preserve_codes,
            glossary=tuple(options.glossary),
        )

    # -- 2. extraction ------------------------------------------------------

    def _source_path(self) -> Path:
        return self.paths.source_path(source_extension(self.state.filename))

    async def _extract(self, engine: FormatEngine) -> ExtractResult:
        self._check_cancel()
        state = self.state
        state.status = JobStatus.extracting
        state.progress.percent = 3.0
        state.progress.message = f"Analyse du document {engine.label}…"
        self._touch()

        paths = self.paths
        paths.ensure()
        # Les caches de traduction sont conservés pour la reprise ; le reste de
        # l'espace de travail est régénéré par l'extraction.
        for child in paths.work_dir.iterdir():
            if child.name == "translated":
                continue
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)

        sink = SegmentSink(paths.segments_path)
        ctx = ExtractContext(
            source_path=self._source_path(),
            work_dir=paths.work_dir,
            source_name=state.filename,
            settings=self.settings,
            sink=sink,
            source_lang=state.options.source_lang,
        )
        try:
            result = await asyncio.to_thread(engine.extract, ctx)
        except FormatError:
            raise
        except ValueError as exc:
            raise ExtractionError(str(exc) or "Le document n'a pas pu être analysé.") from exc
        except Exception as exc:
            logger.exception("Échec inattendu de l'extraction (%s)", self.state.format)
            raise ExtractionError(f"L'analyse du document a échoué : {exc}") from exc
        finally:
            sink.close()

        self._check_cancel()
        result.total_segments = result.total_segments or sink.count
        result.total_characters = result.total_characters or sink.total_characters
        state.preview = SourcePreview(
            kind=result.preview_kind,
            summary=result.preview_text,
            total_blocks=result.total_segments,
            total_characters=result.total_characters,
            blocks=list(sink.preview_blocks),
            warnings=list(result.warnings),
        )
        state.stats.segments_total = int(result.total_segments)
        state.stats.segments_translated = 0
        state.stats.characters_total = int(result.total_characters)
        state.stats.chunks_total = 0
        state.stats.chunks_completed = 0
        state.stats.images_preserved = int(result.images_total or 0)
        state.progress.total_pages = result.total_pages
        state.progress.completed_pages = 0 if result.total_pages is not None else None
        state.progress.total_chapters = result.total_chapters
        state.progress.completed_chapters = 0 if result.total_chapters is not None else None
        state.warnings = _merge_unique(state.warnings, result.warnings)
        state.progress.percent = 10.0
        state.progress.message = result.preview_text or "Extraction terminée."
        self._touch()
        return result

    # -- 3. découpage -------------------------------------------------------

    async def _build_chunks(self, _extract_result: ExtractResult) -> None:
        self._check_cancel()
        state = self.state
        state.progress.message = "Découpage du texte en lots sans perte…"
        self._touch()
        index = await asyncio.to_thread(
            write_chunks_jsonl,
            load_segments(self.paths.segments_path),
            self.settings.chunk_max_chars,
            self.paths.chunks_path,
            self.paths.chunk_index_path,
        )
        self._index = index
        state.stats.segments_total = index.total_segments
        state.stats.characters_total = index.total_characters
        state.stats.chunks_total = index.total_chunks
        state.stats.chunks_completed = 0
        state.progress.chunks_total = index.total_chunks
        state.progress.chunks_completed = 0

    # -- 4. traduction ------------------------------------------------------

    @staticmethod
    def _chunk_label(meta: Any) -> str:
        if getattr(meta, "page", None):
            return f"page {meta.page}"
        title = getattr(meta, "chapter_title", None) or getattr(meta, "label", None)
        if title:
            text = str(title).strip()
            return text if len(text) <= 70 else text[:67].rstrip() + "…"
        return f"lot {meta.index + 1}"

    def _update_progress_context(self, done: int) -> None:
        index = self._index
        assert index is not None
        progress = self.state.progress
        metas = index.chunks
        total = index.total_chunks
        if done >= total:
            progress.eta_seconds = 0.0
            progress.current_page = None
            progress.current_chapter = None
            progress.current_chapter_index = None
            if progress.total_pages is not None:
                progress.completed_pages = progress.total_pages
            if progress.total_chapters is not None:
                progress.completed_chapters = progress.total_chapters
            return

        upcoming = metas[done]
        progress.current_page = upcoming.page
        progress.current_chapter_index = upcoming.chapter
        progress.current_chapter = (upcoming.chapter_title or upcoming.label or "").strip() or None

        pages_all = {m.page for m in metas if m.page is not None}
        pages_done = {m.page for m in metas[:done] if m.page is not None}
        if progress.total_pages is not None or pages_all:
            progress.completed_pages = len(pages_done)
        if progress.total_pages is None and pages_all:
            progress.total_pages = len(pages_all)

        chapters_all = {m.chapter for m in metas if m.chapter is not None}
        chapters_done = {m.chapter for m in metas[:done] if m.chapter is not None}
        if progress.total_chapters is not None or chapters_all:
            progress.completed_chapters = len(chapters_done)
        if progress.total_chapters is None and chapters_all:
            progress.total_chapters = len(chapters_all)

        elapsed = max(0.0, time.monotonic() - self._phase_start)
        average = elapsed / done if done > 0 else 0.0
        progress.eta_seconds = round(average * (total - done), 1)

    async def _translate_all(self) -> None:
        self._check_cancel()
        state = self.state
        index = self._index
        assert index is not None
        if index.total_chunks == 0:
            state.progress.message = "Aucun texte à traduire : le document sera reconstruit tel quel."
            self._touch()
            return

        state.status = JobStatus.translating
        state.progress.percent = 12.0
        state.progress.message = "Traduction en cours…"
        self._phase_start = time.monotonic()
        self._touch()

        provider_options = self._provider_options()
        total = index.total_chunks
        for done, meta in enumerate(index.chunks, start=1):
            self._check_cancel()
            cache_path = self.paths.chunk_cache_path(meta.index)
            chunk = read_chunk(self.paths.chunks_path, index.offsets[meta.index])
            expected_ids = {piece.id for piece in chunk.pieces}
            cached = load_chunk_cache(cache_path, expected_ids)
            if cached is None:
                state.progress.message = (
                    f"Traduction · {self._chunk_label(meta)} · lot {done}/{total}"
                )
                self._touch()
                pieces = await self._translate_pieces(chunk.pieces, meta.index, provider_options)
                if set(pieces.keys()) != expected_ids:
                    raise JobFailure(
                        f"Le lot {meta.index + 1} n'a pas été traduit intégralement.",
                        code="integrity_error",
                    )
                _write_json_atomic(
                    cache_path,
                    {
                        "chunk_index": meta.index,
                        "pieces": pieces,
                        "provider": state.provider_used,
                        "finished_at": time.time(),
                    },
                )
            state.stats.chunks_completed = done
            state.progress.chunks_completed = done
            state.progress.percent = round(12.0 + 78.0 * (done / total), 2)
            self._update_progress_context(done)
            if done < total:
                state.progress.message = (
                    f"Traduction · {self._chunk_label(index.chunks[done])} · lot {done + 1}/{total}"
                )
            self._touch()

    async def _translate_pieces(
        self,
        pieces: Sequence[Piece],
        chunk_index: int,
        options: ProviderCallOptions,
    ) -> dict[str, str]:
        try:
            return await self._translate_batch(pieces, chunk_index, options)
        except _BatchExhausted as exc:
            if len(pieces) <= 1 or self.cancelled:
                raise JobFailure(exc.message, code=exc.code) from exc
            mid = len(pieces) // 2
            self.state.progress.message = (
                f"Lot {chunk_index + 1} : reprise en sous-lots plus petits ({len(pieces)} fragments)…"
            )
            self._touch()
            left = await self._translate_pieces(pieces[:mid], chunk_index, options)
            right = await self._translate_pieces(pieces[mid:], chunk_index, options)
            merged = dict(left)
            merged.update(right)
            return merged

    async def _translate_batch(
        self,
        pieces: Sequence[Piece],
        chunk_index: int,
        options: ProviderCallOptions,
    ) -> dict[str, str]:
        guarded: list[tuple[str, ProtectedText]] = []
        units: list[TranslationUnit] = []
        for piece in pieces:
            # Préfixe de jeton déterministe : les jetons restent stables entre
            # les tentatives d'un même lot (utile au cache de prompt des LLM).
            guard = protect_text(
                piece.text,
                preserve_names=options.preserve_names,
                preserve_codes=options.preserve_codes,
                glossary=options.glossary,
                token_prefix=f"c{chunk_index:05d}{piece.id}",
            )
            guarded.append((piece.id, guard))
            units.append(TranslationUnit(id=piece.id, text=guard.protected))

        max_retries = max(0, int(self.settings.provider_max_retries))
        attempt = 0
        last_message = "Erreur de traduction inconnue."
        last_code = "provider_error"

        while True:
            self._check_cancel()
            attempt += 1
            self._provider_calls += 1
            self.state.progress.attempts = self._provider_calls
            try:
                raw = await self._invoke_provider(units, options)
                if not isinstance(raw, dict):
                    raise _BatchExhausted(
                        "Le fournisseur n'a pas renvoyé de dictionnaire de traductions.",
                        code="integrity_error",
                    )
                expected = {unit.id for unit in units}
                received = set(raw.keys())
                if received != expected:
                    missing = len(expected - received)
                    extra = len(received - expected)
                    raise _BatchExhausted(
                        "Le fournisseur a renvoyé des fragments non conformes "
                        f"({missing} manquant(s), {extra} en trop).",
                        code="integrity_error",
                    )
                restored: dict[str, str] = {}
                for piece_id, guard in guarded:
                    value = raw.get(piece_id)
                    if not isinstance(value, str) or not value.strip():
                        raise _BatchExhausted(
                            f"Traduction vide ou invalide pour le fragment {piece_id}.",
                            code="integrity_error",
                        )
                    try:
                        translated = restore_text(value, guard)
                    except TextIntegrityError as exc:
                        raise _BatchExhausted(
                            f"Sortie non fidèle pour le fragment {piece_id} : {exc}",
                            code="integrity_error",
                        ) from exc
                    if not translated.strip():
                        raise _BatchExhausted(
                            f"Traduction vide après restauration pour le fragment {piece_id}.",
                            code="integrity_error",
                        )
                    restored[piece_id] = translated
                return restored
            except (JobFailure, JobCancelled):
                raise
            except TranslationProviderError as exc:
                if not exc.retryable:
                    raise JobFailure(exc.message, code=exc.code or "provider_error") from exc
                last_message = exc.message
                last_code = exc.code or "provider_error"
            except _BatchExhausted as exc:
                last_message = exc.message
                last_code = exc.code
            except asyncio.TimeoutError:
                last_message = (
                    "Le fournisseur n'a pas répondu dans le délai imparti "
                    f"({self.settings.provider_timeout_seconds:.0f} s)."
                )
                last_code = "timeout"
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # fournisseur défaillant de façon inattendue
                logger.exception("Erreur inattendue du fournisseur de traduction")
                last_message = f"Erreur du fournisseur de traduction : {exc}"
                last_code = "provider_error"

            if attempt > max_retries:
                raise _BatchExhausted(
                    f"{last_message} ({attempt} tentative(s))", code=last_code
                )

            delay = min(
                self.settings.max_retry_backoff_seconds,
                self.settings.retry_backoff_seconds * (2 ** (attempt - 1)),
            )
            self.state.progress.message = (
                f"Nouvelle tentative {attempt + 1}/{max_retries + 1} · {last_message}"
            )
            self._touch()
            if delay > 0:
                await self._sleep_or_cancel(delay)

    async def _sleep_or_cancel(self, delay: float) -> None:
        try:
            await asyncio.wait_for(self._cancel_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            return
        raise JobCancelled()

    async def _invoke_provider(
        self,
        units: Sequence[TranslationUnit],
        options: ProviderCallOptions,
    ) -> Any:
        provider = self._provider
        assert provider is not None
        task = asyncio.create_task(provider.translate(units, options))
        cancel_wait = asyncio.create_task(self._cancel_event.wait())
        try:
            done, _pending = await asyncio.wait(
                {task, cancel_wait},
                timeout=self.settings.provider_timeout_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if task in done:
                try:
                    return task.result()
                except asyncio.CancelledError as exc:
                    raise _BatchExhausted(
                        "Le fournisseur a interrompu sa réponse.", code="provider_error"
                    ) from exc
            task.cancel()
            try:
                await task
            except BaseException:
                pass
            if self._cancel_event.is_set():
                raise JobCancelled()
            raise asyncio.TimeoutError()
        except asyncio.CancelledError:
            if not task.done():
                task.cancel()
            raise
        finally:
            if not cancel_wait.done():
                cancel_wait.cancel()
            try:
                await cancel_wait
            except BaseException:
                pass

    # -- 5. réassemblage + reconstruction ----------------------------------

    async def _rebuild(self, engine: FormatEngine) -> None:
        self._check_cancel()
        state = self.state
        state.status = JobStatus.rebuilding
        state.progress.percent = 92.0
        state.progress.message = "Réassemblage et reconstruction du document français…"
        state.progress.eta_seconds = None
        self._touch()

        chunks: list[Chunk] = list(iter_chunks_jsonl(self.paths.chunks_path))
        piece_translations: dict[str, str] = {}
        for chunk in chunks:
            cache_path = self.paths.chunk_cache_path(chunk.index)
            cached = load_chunk_cache(cache_path, {piece.id for piece in chunk.pieces})
            if cached is None:
                raise JobFailure(
                    f"Lot {chunk.index + 1} : traduction partielle ou absente du cache. "
                    "Reprenez la tâche pour terminer la traduction.",
                    code="integrity_error",
                )
            piece_translations.update(cached)

        try:
            translations = reassemble_segments(chunks, piece_translations)
        except ChunkIntegrityError as exc:
            raise JobFailure(f"Réassemblage impossible : {exc}", code="integrity_error") from exc

        expected_segments = {segment.id for segment in load_segments(self.paths.segments_path)}
        if set(translations.keys()) != expected_segments:
            missing = sorted(expected_segments - set(translations.keys()))
            raise JobFailure(
                f"Couverture incomplète : {len(missing)} bloc(s) sans traduction (ex. {missing[0]}).",
                code="integrity_error",
            )

        fallback_ext = engine.extensions[0] if engine.extensions else ""
        output_name = output_filename_for(state.filename, state.format, fallback_ext)
        output_path = self.paths.output_dir / output_name
        self.paths.output_dir.mkdir(parents=True, exist_ok=True)
        ctx = RebuildContext(
            source_path=self._source_path(),
            work_dir=self.paths.work_dir,
            output_path=output_path,
            source_name=state.filename,
            settings=self.settings,
            translations=translations,
        )
        try:
            result = await asyncio.to_thread(engine.rebuild, ctx)
        except FormatError:
            raise
        except Exception as exc:
            logger.exception("Échec inattendu de la reconstruction (%s)", self.state.format)
            raise RebuildError(f"La reconstruction du document a échoué : {exc}") from exc

        self._check_cancel()
        integrity = result.integrity
        if not integrity.verified:
            raise JobFailure(
                "La vérification d'intégrité du document final a échoué : le fichier n'est pas proposé.",
                code="integrity_error",
            )
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise JobFailure("Le fichier français n'a pas pu être produit.", code="rebuild_error")

        state.integrity = integrity
        state.warnings = _merge_unique(state.warnings, result.warnings)
        state.stats.segments_translated = len(translations)
        state.stats.chunks_completed = len(chunks)
        state.stats.assets_verified = integrity.assets_unchanged
        if integrity.images_total:
            state.stats.images_preserved = integrity.images_unchanged
        state.output_filename = output_name

        state.status = JobStatus.completed
        state.progress.percent = 100.0
        state.progress.message = "Traduction terminée — vérification d'intégrité réussie."
        state.progress.current_page = None
        state.progress.current_chapter = None
        state.progress.current_chapter_index = None
        if state.progress.total_pages is not None:
            state.progress.completed_pages = state.progress.total_pages
        if state.progress.total_chapters is not None:
            state.progress.completed_chapters = state.progress.total_chapters
        state.progress.eta_seconds = 0.0
        state.error = None
        state.error_code = None
        now = time.time()
        state.completed_at = now
        state.updated_at = now
        if self.on_update is not None:
            self.on_update()
