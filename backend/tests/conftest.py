from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest  # noqa: E402

from app.config import Settings  # noqa: E402


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Réglages de test isolés : sauvegardes/pauses à zéro, répertoire temporaire."""
    s = Settings(
        data_dir=tmp_path / "data",
        retry_backoff_seconds=0.0,
        max_retry_backoff_seconds=0.0,
        provider_timeout_seconds=5.0,
        provider_max_retries=2,
        chunk_max_chars=2800,
        default_provider="auto",
        auto_order=["demo"],
        retention_hours=0.0,
    )
    s.ensure_directories()
    return s
