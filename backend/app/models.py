"""Modèles Pydantic partagés par l'API, la file d'attente et les moteurs."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class JobStatus(str, Enum):
    queued = "queued"
    extracting = "extracting"
    translating = "translating"
    rebuilding = "rebuilding"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"

    @property
    def terminal(self) -> bool:
        return self in {JobStatus.completed, JobStatus.failed, JobStatus.cancelled}


class GlossaryEntry(BaseModel):
    source: str = Field(min_length=1, max_length=2000)
    target: str = Field(min_length=1, max_length=2000)

    @field_validator("source", "target")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Un terme de glossaire ne peut pas être vide.")
        return value


class JobOptions(BaseModel):
    """Options de traduction choisies par l'utilisateur.

    La langue cible est volontairement fixée au français : l'application est
    spécialisée sur la traduction fidèle vers le français.
    """

    source_lang: str = "auto"
    target_lang: Literal["fr"] = "fr"
    preserve_names: bool = True
    preserve_codes: bool = True
    glossary: list[GlossaryEntry] = Field(default_factory=list)
    provider: str = "auto"

    @field_validator("source_lang")
    @classmethod
    def _normalize_lang(cls, value: str) -> str:
        value = (value or "auto").strip().lower().replace("_", "-")
        if value == "auto":
            return "auto"
        if not value.replace("-", "").isalpha() or not (2 <= len(value) <= 12):
            raise ValueError("Code de langue source invalide.")
        return value

    @field_validator("provider")
    @classmethod
    def _normalize_provider(cls, value: str) -> str:
        value = (value or "auto").strip().lower()
        return value or "auto"


class PreviewBlock(BaseModel):
    label: str | None = None
    text: str


class SourcePreview(BaseModel):
    kind: str = "text"
    summary: str = ""
    total_blocks: int = 0
    total_characters: int = 0
    blocks: list[PreviewBlock] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class JobProgress(BaseModel):
    percent: float = 0.0
    message: str = "En file d'attente"
    chunks_completed: int = 0
    chunks_total: int = 0
    current_page: int | None = None
    completed_pages: int | None = None
    total_pages: int | None = None
    current_chapter: str | None = None
    current_chapter_index: int | None = None
    completed_chapters: int | None = None
    total_chapters: int | None = None
    eta_seconds: float | None = None
    attempts: int = 0


class JobStats(BaseModel):
    segments_total: int = 0
    segments_translated: int = 0
    chunks_total: int = 0
    chunks_completed: int = 0
    characters_total: int = 0
    images_preserved: int = 0
    assets_verified: int = 0


class IntegrityReport(BaseModel):
    verified: bool = True
    assets_total: int = 0
    assets_unchanged: int = 0
    images_total: int = 0
    images_unchanged: int = 0
    notes: list[str] = Field(default_factory=list)


class JobState(BaseModel):
    id: str
    filename: str
    format: str
    media_type: str
    size_bytes: int
    created_at: float
    updated_at: float
    status: JobStatus = JobStatus.queued
    options: JobOptions = Field(default_factory=JobOptions)
    provider_requested: str = "auto"
    provider_used: str | None = None
    provider_used_label: str | None = None
    provider_is_demo: bool = False
    progress: JobProgress = Field(default_factory=JobProgress)
    stats: JobStats = Field(default_factory=JobStats)
    error: str | None = None
    error_code: str | None = None
    preview: SourcePreview | None = None
    output_filename: str | None = None
    integrity: IntegrityReport | None = None
    warnings: list[str] = Field(default_factory=list)
    completed_at: float | None = None


class JobSummary(BaseModel):
    id: str
    filename: str
    format: str
    size_bytes: int
    status: JobStatus
    created_at: float
    updated_at: float
    percent: float
    provider_used_label: str | None = None


class ProviderDescriptor(BaseModel):
    id: str
    label: str
    description: str
    kind: str
    is_local: bool
    requires_key: bool
    is_demo: bool = False
    available: bool = True
    detail: str = ""
    model: str | None = None

    def public_dict(self) -> dict:
        """Ne contient jamais de clé API : uniquement des informations d'affichage."""
        return self.model_dump()
