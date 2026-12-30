from __future__ import annotations

import asyncio
import re
import time
from dataclasses import replace
from pathlib import Path

import pytest

from app.config import Settings
from app.core.storage import job_paths
from app.core.store import JobStore
from app.formats.registry import registry as format_registry
from app.models import GlossaryEntry, JobOptions, JobState, JobStatus
from app.services.queue import JobConflictError, JobManager, JobNotFoundError
from tests.helpers import (
    BlockingProvider,
    FakeProvider,
    fatal_error,
    make_registry,
    retryable_error,
    submit_job,
    wait_terminal,
)

_TOKEN_RE = re.compile(r"\{\{TFFKEEP_[^}]+\}\}")


async def _start(settings: Settings, *providers):
    store = JobStore(settings.data_dir / "jobs.sqlite3")
    registry = make_registry(settings, *providers)
    manager = JobManager(settings, store, registry, format_registry)
    await manager.start()
    return store, registry, manager


def _success(provider, units, options):
    return {unit.id: f"FR:{unit.text}" for unit in units}


# ---------------------------------------------------------------------------
# Cas nominal et mode démo
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_happy_path_txt_progress_stats_and_output(settings):
    provider = FakeProvider("fake")
    store, _registry, manager = await _start(settings, provider)
    try:
        job = await submit_job(
            settings, store, manager, "note.txt", "Hello world.\nSecond line.\n".encode("utf-8")
        )
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        assert final.error is None and final.error_code is None
        assert final.provider_requested == "fake" and final.provider_used == "fake"
        assert final.provider_used_label == "Faux fournisseur"
        assert final.provider_is_demo is False
        assert final.warnings == []

        paths = job_paths(settings, job.id)
        assert final.output_filename == "note.fr.txt"
        output = paths.output_dir / final.output_filename
        assert output.is_file()
        assert output.read_text(encoding="utf-8") == "FR:Hello world.\nFR:Second line.\n"

        assert final.stats.segments_total == 2
        assert final.stats.segments_translated == 2
        assert final.stats.chunks_total == 1 == final.stats.chunks_completed
        assert final.stats.characters_total == len("Hello world.") + len("Second line.")
        assert final.integrity is not None and final.integrity.verified is True
        assert final.progress.percent == 100.0
        assert final.progress.chunks_completed == final.progress.chunks_total == 1
        assert final.progress.eta_seconds == 0.0
        assert final.completed_at is not None and final.completed_at >= final.created_at
        assert final.preview is not None
        assert final.preview.blocks[0].text == "Hello world."
        assert final.preview.total_blocks == 2
        # Fichiers de travail : segments, lots, cache de traduction.
        assert paths.segments_path.is_file() and paths.chunks_path.is_file()
        assert paths.chunk_cache_path(0).is_file()
        assert len(provider.calls) == 1
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_demo_provider_marks_task_as_demo_with_clear_warning(settings):
    # Le registre réel choisit « demo » via AUTO_PROVIDER_ORDER (configuré à ["demo"]).
    store, _registry, manager = await _start(settings)
    try:
        job = await submit_job(
            settings,
            store,
            manager,
            "demo.txt",
            b"Hello world. This is a faithful book.\n",
            JobOptions(provider="auto"),
        )
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        assert final.provider_requested == "auto"
        assert final.provider_used == "demo"
        assert final.provider_is_demo is True
        assert any("Mode démonstration" in w for w in final.warnings)
        output = job_paths(settings, job.id).output_dir / final.output_filename
        text = output.read_text(encoding="utf-8")
        assert "Bonjour" in text and "monde" in text
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_options_are_forwarded_to_provider_and_glossary_applied(settings):
    provider = FakeProvider("fake")
    store, _registry, manager = await _start(settings, provider)
    try:
        options = JobOptions(
            provider="fake",
            source_lang="en",
            target_lang="fr",
            preserve_names=False,
            preserve_codes=False,
            glossary=[GlossaryEntry(source="cloud", target="nuage")],
        )
        job = await submit_job(
            settings, store, manager, "opts.txt", b"The cloud is here. Hello world.\n", options
        )
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        sent = provider.call_args[0]
        assert sent.source_lang == "en" and sent.target_lang == "fr"
        assert sent.preserve_names is False and sent.preserve_codes is False
        assert [(g.source, g.target) for g in sent.glossary] == [("cloud", "nuage")]
        output = job_paths(settings, job.id).output_dir / final.output_filename
        assert "nuage" in output.read_text(encoding="utf-8")
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_unknown_provider_fails_with_explicit_code(settings):
    store, _registry, manager = await _start(settings)
    try:
        job = await submit_job(
            settings,
            store,
            manager,
            "x.txt",
            b"Hello.\n",
            JobOptions(provider="fournisseur_inexistant"),
        )
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.failed
        assert final.error_code == "provider_unknown"
        assert "fournisseur_inexistant" in (final.error or "")
    finally:
        await manager.stop()
        store.close()


# ---------------------------------------------------------------------------
# Retries, erreurs, intégrité, découpage récursif
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_transient_errors_are_retried_until_success(settings):
    def handler(provider, units, options):
        if len(provider.calls) <= 2:
            raise retryable_error("Service momentanément indisponible")
        return _success(provider, units, options)

    provider = FakeProvider("fake", handler=handler)
    store, _registry, manager = await _start(settings, provider)
    try:
        job = await submit_job(settings, store, manager, "retry.txt", b"Hello world.\n")
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        assert len(provider.calls) == 3
        assert final.progress.attempts == 3
        output = job_paths(settings, job.id).output_dir / final.output_filename
        assert output.read_text(encoding="utf-8") == "FR:Hello world.\n"
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_non_retryable_provider_error_fails_immediately(settings):
    def handler(provider, units, options):
        raise fatal_error("Clé refusée par le fournisseur.", code="auth")

    provider = FakeProvider("fake", handler=handler)
    store, _registry, manager = await _start(settings, provider)
    try:
        job = await submit_job(settings, store, manager, "auth.txt", b"Hello world.\n")
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.failed
        assert final.error_code == "auth"
        assert "Clé refusée" in (final.error or "")
        assert len(provider.calls) == 1
        assert final.progress.current_page is None and final.progress.current_chapter is None
        # Aucun document de sortie n'est publié en cas d'échec.
        assert final.output_filename is None
        out_dir = job_paths(settings, job.id).output_dir
        assert not out_dir.exists() or not any(out_dir.iterdir())
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_exhausted_retries_fail_single_piece_with_temporary_code(settings):
    settings2 = replace(settings, provider_max_retries=1)

    def handler(provider, units, options):
        raise retryable_error("Service indisponible")

    provider = FakeProvider("fake", handler=handler)
    store, _registry, manager = await _start(settings2, provider)
    try:
        job = await submit_job(settings2, store, manager, "down.txt", b"Hello world.\n")
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.failed
        assert final.error_code == "temporary"
        assert len(provider.calls) == 2
        assert "2 tentative(s)" in (final.error or "")
        assert "Service indisponible" in (final.error or "")
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_timeout_is_reported_and_retried(settings):
    settings2 = replace(settings, provider_timeout_seconds=0.05, provider_max_retries=1)
    calls = {"n": 0}

    async def handler(provider, units, options):
        calls["n"] += 1
        if calls["n"] == 1:
            await asyncio.sleep(5)
        return {unit.id: f"FR:{unit.text}" for unit in units}

    provider = FakeProvider("fake", handler=handler)
    store, _registry, manager = await _start(settings2, provider)
    try:
        job = await submit_job(settings2, store, manager, "slow.txt", b"Hello world.\n")
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        assert len(provider.calls) == 2
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_integrity_failure_splits_batch_recursively_until_success(settings):
    settings2 = replace(settings, provider_max_retries=0, chunk_max_chars=500)
    text = "Visit https://example.com/docs for details.\nWrite to support@example.org for help.\n"

    def handler(provider, units, options):
        # Le premier appel « oublie » les jetons protégés : lot rejeté puis scindé.
        if len(provider.calls) == 1:
            return {unit.id: _TOKEN_RE.sub("", unit.text) for unit in units}
        return _success(provider, units, options)

    provider = FakeProvider("fake", handler=handler)
    store, _registry, manager = await _start(settings2, provider)
    try:
        job = await submit_job(settings2, store, manager, "guard.txt", text.encode("utf-8"))
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        # 1er appel : 2 fragments ; puis 2 sous-lots d'un fragment chacun.
        assert [len(call) for call in provider.calls] == [2, 1, 1]
        assert len(provider.calls[0]) == 2
        assert {call[0].id for call in provider.calls[1:]} == {unit.id for unit in provider.calls[0]}
        output = job_paths(settings2, job.id).output_dir / final.output_filename
        result = output.read_text(encoding="utf-8")
        assert "FR:Visit https://example.com/docs for details." in result
        assert "FR:Write to support@example.org for help." in result
        assert "TFFKEEP" not in result
        assert final.progress.attempts == 3
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_permanent_token_loss_on_single_piece_fails_with_integrity_error(settings):
    settings2 = replace(settings, provider_max_retries=0)

    def handler(provider, units, options):
        return {unit.id: _TOKEN_RE.sub("", unit.text) for unit in units}

    provider = FakeProvider("fake", handler=handler)
    store, _registry, manager = await _start(settings2, provider)
    try:
        job = await submit_job(
            settings2, store, manager, "url.txt", b"Visit https://example.com/docs now.\n"
        )
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.failed
        assert final.error_code == "integrity_error"
        assert "non fidèle" in (final.error or "") or "jeton" in (final.error or "")
        assert len(provider.calls) == 1
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_partial_provider_response_is_rejected_then_split(settings):
    settings2 = replace(settings, provider_max_retries=0)

    def handler(provider, units, options):
        if len(provider.calls) == 1:
            # Réponse partielle : une seule clé renvoyée sur deux.
            first = units[0]
            return {first.id: f"FR:{first.text}"}
        return _success(provider, units, options)

    provider = FakeProvider("fake", handler=handler)
    store, _registry, manager = await _start(settings2, provider)
    try:
        job = await submit_job(
            settings2, store, manager, "part.txt", b"First sentence here.\nSecond sentence here.\n"
        )
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        assert [len(call) for call in provider.calls] == [2, 1, 1]
    finally:
        await manager.stop()
        store.close()


# ---------------------------------------------------------------------------
# Cache de lots, reprise, redémarrage
# ---------------------------------------------------------------------------

_THREE_LINES = "First line about the sea.\nSecond line about the sun.\nThird line about the moon.\n"


@pytest.mark.asyncio
async def test_resume_reuses_cached_chunks_and_only_translates_remaining(settings):
    settings2 = replace(settings, chunk_max_chars=40, provider_max_retries=0)

    def handler(provider, units, options):
        # 2e appel = lot 1 : panne fatale simulée après le succès du lot 0.
        if len(provider.calls) == 2:
            raise fatal_error("Panne simulée du fournisseur.", code="simulated_outage")
        return _success(provider, units, options)

    provider = FakeProvider("fake", handler=handler)
    store, _registry, manager = await _start(settings2, provider)
    try:
        job = await submit_job(settings2, store, manager, "long.txt", _THREE_LINES.encode("utf-8"))
        failed = await wait_terminal(store, job.id)
        assert failed.status == JobStatus.failed
        assert failed.error_code == "simulated_outage"
        paths = job_paths(settings2, job.id)
        assert paths.chunk_cache_path(0).is_file()
        assert not paths.chunk_cache_path(1).is_file()
        assert failed.stats.chunks_total >= 3
        assert failed.stats.chunks_completed == 1
        first_call_ids = {u.id for u in provider.calls[0]}

        resumed = await manager.resume(job.id)
        assert resumed.status == JobStatus.queued
        assert resumed.error is None and resumed.completed_at is None
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error

        # Les appels postérieurs à la reprise ne contiennent aucun fragment du lot 0.
        later = provider.calls[2:]
        later_ids = {unit.id for call in later for unit in call}
        assert later_ids
        assert later_ids.isdisjoint(first_call_ids)
        assert len(later) == final.stats.chunks_total - 1
        output = paths.output_dir / final.output_filename
        assert output.read_text(encoding="utf-8") == (
            "FR:First line about the sea.\nFR:Second line about the sun.\nFR:Third line about the moon.\n"
        )
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_restart_recovers_non_terminal_jobs_from_store(settings):
    settings2 = replace(settings, chunk_max_chars=40, provider_max_retries=0)

    def failing_handler(provider, units, options):
        if len(provider.calls) == 2:
            raise fatal_error("Coupure.", code="outage")
        return _success(provider, units, options)

    provider = FakeProvider("fake", handler=failing_handler)
    store, _registry, manager = await _start(settings2, provider)
    try:
        job = await submit_job(settings2, store, manager, "crash.txt", _THREE_LINES.encode("utf-8"))
        failed = await wait_terminal(store, job.id)
        assert failed.status == JobStatus.failed and failed.stats.chunks_completed == 1
        first_call_ids = {u.id for u in provider.calls[0]}

        # Simule un arrêt brutal en pleine traduction : l'état en base est non terminal.
        crashed = store.get(job.id)
        crashed.status = JobStatus.translating
        crashed.error = None
        crashed.error_code = None
        crashed.completed_at = None
        store.save(crashed)
        await manager.stop()

        # Nouveau processus : le gestionnaire reprend automatiquement la tâche.
        provider.handler = _success
        manager2 = JobManager(settings2, store, _registry, format_registry)
        await manager2.start()
        try:
            final = await wait_terminal(store, job.id)
            assert final.status == JobStatus.completed, final.error
            later = provider.calls[2:]
            later_ids = {unit.id for call in later for unit in call}
            assert later_ids and later_ids.isdisjoint(first_call_ids)
            assert len(later) == final.stats.chunks_total - 1
        finally:
            await manager2.stop()
    finally:
        await manager.stop()
        store.close()


# ---------------------------------------------------------------------------
# Annulation, file d'attente, suppression, purge
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancel_interrupts_running_provider_call_and_resume_completes(settings):
    provider = BlockingProvider("fake")
    store, _registry, manager = await _start(settings, provider)
    try:
        started = asyncio.Event()
        release = asyncio.Event()
        provider.arm(started, release)
        job = await submit_job(settings, store, manager, "block.txt", b"Hello world.\n")
        await asyncio.wait_for(started.wait(), timeout=5.0)
        running = store.get(job.id)
        assert running is not None and running.status == JobStatus.translating
        assert provider.call_count == 1

        # Suppression impossible pendant que la tâche est active.
        with pytest.raises(JobConflictError):
            await manager.delete(job.id)

        cancelled = await manager.cancel(job.id)
        assert cancelled is not None
        assert cancelled.status == JobStatus.cancelled
        assert cancelled.error_code == "cancelled"
        assert cancelled.completed_at is not None
        assert cancelled.progress.current_page is None
        assert not manager.is_active(job.id)
        paths = job_paths(settings, job.id)
        assert not paths.output_dir.exists() or not any(paths.output_dir.iterdir())

        # Reprise après annulation : le fournisseur est de nouveau appelé et aboutit.
        release.set()
        resumed = await manager.resume(job.id)
        assert resumed.status == JobStatus.queued
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        assert provider.call_count == 2
        output = paths.output_dir / final.output_filename
        assert output.read_text(encoding="utf-8") == "FR:Hello world.\n"
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_cancel_queued_job_prevents_it_from_running(settings):
    settings2 = replace(settings, worker_concurrency=1)
    provider = BlockingProvider("fake")
    store, _registry, manager = await _start(settings2, provider)
    try:
        started = asyncio.Event()
        release = asyncio.Event()
        provider.arm(started, release)
        job_a = await submit_job(settings2, store, manager, "a.txt", b"First job.\n")
        await asyncio.wait_for(started.wait(), timeout=5.0)
        job_b = await submit_job(settings2, store, manager, "b.txt", b"Second job.\n")
        queued = store.get(job_b.id)
        assert queued is not None and queued.status == JobStatus.queued

        cancelled = await manager.cancel(job_b.id)
        assert cancelled is not None and cancelled.status == JobStatus.cancelled
        assert cancelled.error_code == "cancelled"

        release.set()
        final_a = await wait_terminal(store, job_a.id)
        assert final_a.status == JobStatus.completed
        final_b = store.get(job_b.id)
        assert final_b is not None and final_b.status == JobStatus.cancelled
        await asyncio.sleep(0.05)
        assert provider.call_count == 1  # la tâche B annulée n'a jamais été exécutée
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_cancel_terminal_job_is_noop_and_resume_rules(settings):
    provider = FakeProvider("fake")
    store, _registry, manager = await _start(settings, provider)
    try:
        job = await submit_job(settings, store, manager, "ok.txt", b"Hello world.\n")
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed

        same = await manager.cancel(job.id)
        assert same is not None and same.status == JobStatus.completed

        with pytest.raises(JobConflictError):
            await manager.resume(job.id)
        with pytest.raises(JobNotFoundError):
            await manager.resume("inconnu")
        assert await manager.cancel("inconnu") is None
        assert await manager.delete("inconnu") is False
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_delete_completed_job_removes_database_row_and_files(settings):
    provider = FakeProvider("fake")
    store, _registry, manager = await _start(settings, provider)
    try:
        job = await submit_job(settings, store, manager, "del.txt", b"Hello world.\n")
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed
        paths = job_paths(settings, job.id)
        assert paths.root.exists()
        assert await manager.delete(job.id) is True
        assert store.get(job.id) is None
        assert not paths.root.exists()
        assert await manager.delete(job.id) is False
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_purge_expired_removes_only_old_terminal_jobs(settings):
    provider = FakeProvider("fake")
    store, _registry, manager = await _start(settings, provider)
    try:
        old_job = await submit_job(settings, store, manager, "old.txt", b"Old text here.\n")
        old_final = await wait_terminal(store, old_job.id)
        await asyncio.sleep(0.05)
        new_job = await submit_job(settings, store, manager, "new.txt", b"New text here.\n")
        new_final = await wait_terminal(store, new_job.id)

        old_state = store.get(old_job.id)
        old_state.updated_at = time.time() - 7200.0
        store.save(old_state)
        manager.settings = replace(settings, retention_hours=1.0)

        removed = manager.purge_expired()
        assert removed == 1
        assert store.get(old_job.id) is None
        assert not job_paths(settings, old_job.id).root.exists()
        assert store.get(new_job.id) is not None
        assert job_paths(settings, new_job.id).root.exists()
    finally:
        await manager.stop()
        store.close()


# ---------------------------------------------------------------------------
# Progression par chapitre / page
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_markdown_chapter_progress_is_reported(settings):
    provider = FakeProvider("fake")
    store, _registry, manager = await _start(settings, provider)
    try:
        markdown = b"# One\n\nAlpha text.\n\n# Two\n\nBeta text.\n"
        job = await submit_job(settings, store, manager, "chapters.md", markdown)
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        assert final.progress.total_chapters == 2
        assert final.progress.completed_chapters == 2
        assert final.progress.chunks_total == 2 == final.progress.chunks_completed
        assert final.progress.current_chapter is None
        assert final.progress.current_chapter_index is None
        out = job_paths(settings, job.id).output_dir / final.output_filename
        text = out.read_text(encoding="utf-8")
        assert "# FR:One" in text and "# FR:Two" in text
        assert "FR:Alpha text." in text and "FR:Beta text." in text
    finally:
        await manager.stop()
        store.close()


@pytest.mark.asyncio
async def test_empty_text_document_completes_without_provider_call(settings):
    provider = FakeProvider("fake")
    store, _registry, manager = await _start(settings, provider)
    try:
        # Un TXT ne contenant que des lignes vides / espaces : aucun segment.
        job = await submit_job(settings, store, manager, "vide.txt", b"\n   \n\t\n")
        final = await wait_terminal(store, job.id)
        assert final.status == JobStatus.completed, final.error
        assert final.stats.segments_total == 0
        assert len(provider.calls) == 0
        out = job_paths(settings, job.id).output_dir / final.output_filename
        assert out.read_text(encoding="utf-8") == "\n   \n\t\n"
    finally:
        await manager.stop()
        store.close()
