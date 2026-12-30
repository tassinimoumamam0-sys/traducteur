"""Configuration centralisée de l'API Traducteur Fidèle FR."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parent.parent
APP_ROOT = Path(__file__).resolve().parent

# Charge backend/.env s'il existe, sans jamais écraser les variables déjà
# définies dans l'environnement du processus (priorité au système).
load_dotenv(BACKEND_ROOT / ".env", override=False)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "oui"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return float(raw)


def _env_list(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if raw is None:
        return default
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass
class Settings:
    """Paramètres de l'application.

    Aucun de ces réglages n'impose de plafond de mots, de pages ou de taille de
    fichier. Les valeurs configurables (taille des lots, timeouts, tentatives)
    sont uniquement des paramètres techniques de traitement et de reprise.
    """

    data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("DATA_DIR", str(BACKEND_ROOT / "data")))
    )
    fonts_dir: Path = field(default_factory=lambda: APP_ROOT / "assets" / "fonts")

    # Serveur / interface
    cors_origins: list[str] = field(
        default_factory=lambda: _env_list(
            "CORS_ORIGINS",
            ["http://localhost:3000", "http://127.0.0.1:3000"],
        )
    )

    # File d'attente et lots
    worker_concurrency: int = field(default_factory=lambda: max(1, _env_int("WORKER_CONCURRENCY", 1)))
    chunk_max_chars: int = field(default_factory=lambda: max(200, _env_int("CHUNK_MAX_CHARS", 2800)))
    provider_timeout_seconds: float = field(
        default_factory=lambda: max(5.0, _env_float("PROVIDER_TIMEOUT_SECONDS", 120.0))
    )
    provider_max_retries: int = field(
        default_factory=lambda: max(0, _env_int("PROVIDER_MAX_RETRIES", 3))
    )
    retry_backoff_seconds: float = field(
        default_factory=lambda: max(0.0, _env_float("RETRY_BACKOFF_SECONDS", 1.5))
    )
    max_retry_backoff_seconds: float = field(
        default_factory=lambda: max(0.0, _env_float("MAX_RETRY_BACKOFF_SECONDS", 20.0))
    )
    upload_read_chunk_bytes: int = field(
        default_factory=lambda: max(65536, _env_int("UPLOAD_READ_CHUNK_BYTES", 1024 * 1024))
    )

    # Fournisseurs
    default_provider: str = field(default_factory=lambda: os.getenv("DEFAULT_PROVIDER", "auto").strip())
    auto_order: list[str] = field(
        default_factory=lambda: _env_list(
            "AUTO_PROVIDER_ORDER",
            ["ollama", "libretranslate", "openai", "openai_compat", "deepl", "demo"],
        )
    )

    # Ollama (LLM local, API compatible OpenAI)
    ollama_base_url: str = field(
        default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1").rstrip("/")
    )
    ollama_model: str = field(
        default_factory=lambda: os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct").strip()
    )

    # LibreTranslate (auto-hébergeable)
    libretranslate_url: str = field(
        default_factory=lambda: os.getenv("LIBRETRANSLATE_URL", "http://127.0.0.1:5000").rstrip("/")
    )
    libretranslate_api_key: str = field(
        default_factory=lambda: os.getenv("LIBRETRANSLATE_API_KEY", "").strip()
    )

    # OpenAI (BYOK)
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", "").strip())
    openai_base_url: str = field(
        default_factory=lambda: os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    )
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip())

    # Tout endpoint compatible OpenAI (Groq, Mistral, OpenRouter, LM Studio, vLLM…)
    openai_compat_base_url: str = field(
        default_factory=lambda: os.getenv("OPENAI_COMPAT_BASE_URL", "").rstrip("/")
    )
    openai_compat_api_key: str = field(
        default_factory=lambda: os.getenv("OPENAI_COMPAT_API_KEY", "").strip()
    )
    openai_compat_model: str = field(
        default_factory=lambda: os.getenv("OPENAI_COMPAT_MODEL", "").strip()
    )
    openai_compat_label: str = field(
        default_factory=lambda: os.getenv("OPENAI_COMPAT_LABEL", "LLM compatible OpenAI").strip()
    )

    # DeepL (BYOK optionnel)
    deepl_api_key: str = field(default_factory=lambda: os.getenv("DEEPL_API_KEY", "").strip())
    deepl_base_url: str = field(
        default_factory=lambda: os.getenv("DEEPL_BASE_URL", "https://api-free.deepl.com").rstrip("/")
    )

    # Paramètres LLM
    llm_json_mode: bool = field(default_factory=lambda: _env_bool("LLM_JSON_MODE", True))
    llm_max_tokens: int = field(default_factory=lambda: _env_int("LLM_MAX_TOKENS", 4096))
    llm_temperature: float = field(default_factory=lambda: _env_float("LLM_TEMPERATURE", 0.0))

    # OCR des pages PDF scannées
    ocr_enabled: bool = field(default_factory=lambda: _env_bool("OCR_ENABLED", True))
    ocr_default_languages: str = field(
        default_factory=lambda: os.getenv("OCR_LANGUAGES", "eng+fra").strip() or "eng+fra"
    )
    ocr_dpi: int = field(default_factory=lambda: max(150, _env_int("OCR_DPI", 300)))
    ocr_timeout_seconds: float = field(
        default_factory=lambda: max(10.0, _env_float("OCR_TIMEOUT_SECONDS", 180.0))
    )
    scanned_page_min_chars: int = field(
        default_factory=lambda: max(1, _env_int("SCANNED_PAGE_MIN_CHARS", 12))
    )
    scanned_background_fallback: str = field(
        default_factory=lambda: os.getenv("SCANNED_BACKGROUND_FALLBACK", "#ffffff")
    )

    # Cycle de vie des fichiers (0 = désactivé)
    retention_hours: float = field(
        default_factory=lambda: max(0.0, _env_float("JOB_RETENTION_HOURS", 168.0))
    )

    app_version: str = "1.0.0"

    def ensure_directories(self) -> None:
        (self.data_dir / "jobs").mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
