"""File d'attente asynchrone, cycle de vie des tâches et reprise après redémarrage."""

from __future__ import annotations

import asyncio
import logging
import time

from app.config import Settings
from app.core.storage import job_paths, remove_job_files
from app.core.store import JobStore
from app.formats.base import FormatError
from app.formats.registry import FormatRegistry
from app.formats.registry import registry as default_format_registry
from app.models import JobState, JobStatus
from app.services.translator import JobCancelled, JobFailure, TranslationRunner

logger = logging.getLogger("traducteur_fidele.queue")

_ACTIVE_STATUSES = {
    JobStatus.queued,
    JobStatus.extracting,
    JobStatus.translating,
    JobStatus.rebuilding,
}
_RESUMABLE_STATUSES = {JobStatus.failed, JobStatus.cancelled}


class JobConflictError(Exception):
    """Action impossible dans l'état courant de la tâche."""


class JobNotFoundError(Exception):
    """Tâche inconnue."""


class JobManager:
    """Exécute les tâches en arrière-plan avec une concurrence configurable.

    - `enqueue` place un identifiant dans la file ; des workers asyncio le
      consomment ;
    - l'annulation est coopérative et interrompt aussi l'appel en cours au
      fournisseur ;
    - au démarrage, les tâches non terminales sont remises en file : les lots
      déjà traduits sont relus depuis leur cache, ce qui rend la reprise
      quasi instantanée pour la partie déjà effectuée.
    """

    def __init__(
        self,
        settings: Settings,
        store: JobStore,
        providers,
        formats: FormatRegistry | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.providers = providers
        self.formats = formats or default_format_registry
        self._queue: asyncio.Queue[str] | None = None
        self._workers: list[asyncio.Task] = []
        self._queued_ids: set[str] = set()
        self._runners: dict[str, TranslationRunner] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._done_events: dict[str, asyncio.Event] = {}
        self._started = False

    # -- cycle de vie -------------------------------------------------------

    async def start(self) -> None:
        if self._started:
            return
        self._queue = asyncio.Queue()
        self._started = True
        try:
            await asyncio.to_thread(self.purge_expired)
        except Exception:
            logger.exception("Échec du nettoyage des tâches expirées")

        pending: list[str] = []
        for state in self.store.list_by_statuses(_ACTIVE_STATUSES):
            if state.status != JobStatus.queued:
                state.status = JobStatus.queued
                state.error = None
                state.error_code = None
                state.progress.message = "Reprise après redémarrage du serveur…"
                state.progress.eta_seconds = None
                state.updated_at = time.time()
                self.store.save(state)
            pending.append(state.id)
        for index in range(max(1, int(self.settings.worker_concurrency))):
            self._workers.append(
                asyncio.create_task(self._worker(index), name=f"tff-worker-{index}")
            )
        for job_id in pending:
            self.enqueue(job_id)

    async def stop(self) -> None:
        workers = list(self._workers)
        self._workers.clear()
        for worker in workers:
            worker.cancel()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)
        self._queue = None
        self._queued_ids.clear()
        self._cancel_events.clear()
        self._done_events.clear()
        self._runners.clear()
        self._started = False

    def enqueue(self, job_id: str) -> None:
        if not self._started or self._queue is None:
            raise RuntimeError("Le gestionnaire de tâches n'est pas démarré.")
        if job_id in self._queued_ids:
            return
        self._queued_ids.add(job_id)
        self._queue.put_nowait(job_id)

    def is_active(self, job_id: str) -> bool:
        return job_id in self._queued_ids or job_id in self._runners

    # -- boucle des workers -------------------------------------------------

    async def _worker(self, _index: int) -> None:
        assert self._queue is not None
        queue = self._queue
        while True:
            try:
                job_id = await queue.get()
            except asyncio.CancelledError:
                raise
            try:
                if job_id not in self._queued_ids:
                    continue
                self._queued_ids.discard(job_id)
                state = self.store.get(job_id)
                if state is None or state.status.terminal:
                    continue
                await self._process(state)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Erreur interne du worker pour la tâche %s", job_id)
            finally:
                queue.task_done()

    async def _process(self, state: JobState) -> None:
        job_id = state.id
        cancel_event = asyncio.Event()
        done_event = asyncio.Event()
        self._cancel_events[job_id] = cancel_event
        self._done_events[job_id] = done_event
        runner = TranslationRunner(
            settings=self.settings,
            providers=self.providers,
            formats=self.formats,
            state=state,
            paths=job_paths(self.settings, job_id),
            on_update=lambda: self.store.save(state),
            cancel_event=cancel_event,
        )
        self._runners[job_id] = runner
        try:
            await runner.run()
        except JobCancelled:
            state.status = JobStatus.cancelled
            state.error = "Traitement annulé par l'utilisateur."
            state.error_code = "cancelled"
            state.progress.message = "Tâche annulée."
            state.progress.eta_seconds = None
        except JobFailure as exc:
            state.status = JobStatus.failed
            state.error = exc.message
            state.error_code = exc.code
            state.progress.message = "Échec du traitement."
            state.progress.eta_seconds = None
        except FormatError as exc:
            state.status = JobStatus.failed
            state.error = exc.message
            state.error_code = exc.code
            state.progress.message = "Échec du traitement."
            state.progress.eta_seconds = None
        except asyncio.CancelledError:
            # Arrêt du serveur : l'état non terminal reste en base et la tâche
            # sera reprise automatiquement au prochain démarrage.
            raise
        except Exception as exc:
            logger.exception("Erreur interne pendant le traitement de la tâche %s", job_id)
            state.status = JobStatus.failed
            state.error = f"Erreur interne inattendue : {exc}"
            state.error_code = "internal_error"
            state.progress.message = "Échec du traitement."
            state.progress.eta_seconds = None
        finally:
            now = time.time()
            state.updated_at = now
            if state.status.terminal and state.completed_at is None:
                state.completed_at = now
            if state.status in (JobStatus.failed, JobStatus.cancelled):
                state.progress.current_page = None
                state.progress.current_chapter = None
                state.progress.current_chapter_index = None
            try:
                self.store.save(state)
            except Exception:
                logger.exception("Impossible d'enregistrer l'état final de la tâche %s", job_id)
            self._runners.pop(job_id, None)
            self._cancel_events.pop(job_id, None)
            done_event = self._done_events.pop(job_id, None)
            if done_event is not None:
                done_event.set()

    # -- actions utilisateur ------------------------------------------------

    async def cancel(self, job_id: str) -> JobState | None:
        state = self.store.get(job_id)
        if state is None:
            return None
        if state.status.terminal:
            return state
        now = time.time()
        if job_id in self._queued_ids and job_id not in self._runners:
            self._queued_ids.discard(job_id)
            state.status = JobStatus.cancelled
            state.error = "Traitement annulé par l'utilisateur."
            state.error_code = "cancelled"
            state.progress.message = "Tâche annulée."
            state.updated_at = now
            state.completed_at = now
            self.store.save(state)
            return state

        event = self._cancel_events.get(job_id)
        done_event = self._done_events.get(job_id)
        if event is not None:
            event.set()
            state.progress.message = "Annulation en cours…"
            state.updated_at = now
            self.store.save(state)
            if done_event is not None:
                try:
                    await asyncio.wait_for(done_event.wait(), timeout=8.0)
                except asyncio.TimeoutError:
                    pass
            refreshed = self.store.get(job_id)
            if refreshed is not None:
                return refreshed
            return state

        # Tâche orpheline (non prise en charge par ce processus) : on la clôt.
        state.status = JobStatus.cancelled
        state.error = "Traitement annulé par l'utilisateur."
        state.error_code = "cancelled"
        state.progress.message = "Tâche annulée."
        state.updated_at = now
        state.completed_at = now
        self.store.save(state)
        return state

    async def resume(self, job_id: str) -> JobState:
        state = self.store.get(job_id)
        if state is None:
            raise JobNotFoundError(job_id)
        if state.status not in _RESUMABLE_STATUSES:
            raise JobConflictError(
                "Seule une tâche échouée ou annulée peut être reprise. "
                f"Statut actuel : {state.status.value}."
            )
        state.status = JobStatus.queued
        state.error = None
        state.error_code = None
        state.completed_at = None
        state.progress.message = "Reprise en file d'attente…"
        state.progress.eta_seconds = None
        state.updated_at = time.time()
        self.store.save(state)
        self.enqueue(job_id)
        return state

    async def delete(self, job_id: str) -> bool:
        state = self.store.get(job_id)
        if state is None:
            return False
        if self.is_active(job_id) or not state.status.terminal:
            raise JobConflictError(
                "Cette tâche est encore active : annulez-la puis attendez sa fin avant de la supprimer."
            )
        self.store.delete(job_id)
        await asyncio.to_thread(remove_job_files, self.settings, job_id)
        return True

    def purge_expired(self) -> int:
        hours = float(self.settings.retention_hours)
        if hours <= 0:
            return 0
        cutoff = time.time() - hours * 3600.0
        removed = 0
        for state in self.store.list_terminal_before(cutoff):
            if self.is_active(state.id):
                continue
            self.store.delete(state.id)
            remove_job_files(self.settings, state.id)
            removed += 1
        return removed
