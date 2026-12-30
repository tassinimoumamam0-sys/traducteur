"""Persistance SQLite des tâches (état complet en JSON, reprise après redémarrage)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from app.models import JobState, JobStatus

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    status TEXT NOT NULL,
    state_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
"""


class JobStore:
    """Petit magasin transactionnel ; une seule connexion protégée par un verrou.

    Les états sont de petits documents JSON : les écritures sont atomiques et
    durables (WAL), ce qui permet la reprise exacte après redémarrage.
    """

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            timeout=30.0,
            isolation_level=None,
        )
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    # -- écriture ----------------------------------------------------------

    def create(self, state: JobState) -> None:
        payload = state.model_dump_json()
        with self._lock:
            self._conn.execute(
                "INSERT INTO jobs (id, created_at, updated_at, status, state_json) VALUES (?, ?, ?, ?, ?)",
                (state.id, state.created_at, state.updated_at, state.status.value, payload),
            )

    def save(self, state: JobState) -> None:
        payload = state.model_dump_json()
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE jobs SET updated_at = ?, status = ?, state_json = ? WHERE id = ?",
                (state.updated_at, state.status.value, payload, state.id),
            )
            if cursor.rowcount == 0:
                self._conn.execute(
                    "INSERT INTO jobs (id, created_at, updated_at, status, state_json) VALUES (?, ?, ?, ?, ?)",
                    (state.id, state.created_at, state.updated_at, state.status.value, payload),
                )

    def delete(self, job_id: str) -> bool:
        with self._lock:
            cursor = self._conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            return cursor.rowcount > 0

    # -- lecture -----------------------------------------------------------

    @staticmethod
    def _decode(payload: str) -> JobState | None:
        try:
            return JobState.model_validate_json(payload)
        except Exception:
            return None

    def get(self, job_id: str) -> JobState | None:
        with self._lock:
            row = self._conn.execute("SELECT state_json FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return self._decode(row[0])

    def list_recent(self, limit: int = 30) -> list[JobState]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT state_json FROM jobs ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        states: list[JobState] = []
        for (payload,) in rows:
            state = self._decode(payload)
            if state is not None:
                states.append(state)
        return states

    def list_by_statuses(self, statuses: set[JobStatus]) -> list[JobState]:
        if not statuses:
            return []
        placeholders = ",".join("?" for _ in statuses)
        values = [s.value for s in statuses]
        with self._lock:
            rows = self._conn.execute(
                f"SELECT state_json FROM jobs WHERE status IN ({placeholders}) ORDER BY created_at ASC",
                values,
            ).fetchall()
        states: list[JobState] = []
        for (payload,) in rows:
            state = self._decode(payload)
            if state is not None:
                states.append(state)
        return states

    def list_terminal_before(self, cutoff: float) -> list[JobState]:
        terminal = [JobStatus.completed.value, JobStatus.failed.value, JobStatus.cancelled.value]
        placeholders = ",".join("?" for _ in terminal)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT state_json FROM jobs WHERE status IN ({placeholders}) AND updated_at < ?",
                [*terminal, cutoff],
            ).fetchall()
        states: list[JobState] = []
        for (payload,) in rows:
            state = self._decode(payload)
            if state is not None:
                states.append(state)
        return states
