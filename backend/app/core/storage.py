"""Arborescence de stockage persistant d'une tâche de traduction."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path, PurePath

from app.config import Settings


@dataclass(frozen=True)
class JobPaths:
    root: Path

    @property
    def source_dir(self) -> Path:
        return self.root / "source"

    @property
    def work_dir(self) -> Path:
        return self.root / "work"

    @property
    def output_dir(self) -> Path:
        return self.root / "output"

    @property
    def segments_path(self) -> Path:
        return self.work_dir / "segments.jsonl"

    @property
    def chunks_path(self) -> Path:
        return self.work_dir / "chunks.jsonl"

    @property
    def chunk_index_path(self) -> Path:
        return self.work_dir / "chunks_index.json"

    @property
    def translated_dir(self) -> Path:
        return self.work_dir / "translated"

    def chunk_cache_path(self, chunk_index: int) -> Path:
        return self.translated_dir / f"chunk-{chunk_index:06d}.json"

    def source_path(self, extension: str) -> Path:
        return self.source_dir / f"input{extension}"

    def ensure(self) -> None:
        for directory in (self.source_dir, self.work_dir, self.translated_dir, self.output_dir):
            directory.mkdir(parents=True, exist_ok=True)


def source_extension(filename: str) -> str:
    ext = PurePath(filename).suffix.lower()
    if not ext or len(ext) > 16 or any(ch in ext for ch in "/\\"):
        return ".bin"
    return ext


def job_paths(settings: Settings, job_id: str) -> JobPaths:
    return JobPaths(settings.data_dir / "jobs" / job_id)


def remove_job_files(settings: Settings, job_id: str) -> None:
    root = settings.data_dir / "jobs" / job_id
    shutil.rmtree(root, ignore_errors=True)


def output_filename_for(original_name: str, format_id: str, fallback_extension: str = "") -> str:
    """Nom du fichier français : `roman.epub` → `roman.fr.epub`."""
    name = (original_name or "document").strip() or "document"
    path = PurePath(name)
    stem = path.stem or "document"
    suffix = path.suffix or fallback_extension
    if suffix and not suffix.startswith("."):
        suffix = "." + suffix
    return f"{stem}.fr{suffix}"
