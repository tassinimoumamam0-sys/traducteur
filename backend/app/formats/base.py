"""Socle commun des moteurs de format."""

from __future__ import annotations

import hashlib
import json
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.config import Settings
from app.core.chunking import Segment
from app.models import IntegrityReport, PreviewBlock, SourcePreview


# ---------------------------------------------------------------------------
# Erreurs métier
# ---------------------------------------------------------------------------


class FormatError(Exception):
    """Erreur de traitement documentaire avec un code et un message utilisateur."""

    def __init__(self, message: str, *, code: str = "format_error"):
        super().__init__(message)
        self.message = message
        self.code = code


class UnsupportedFormatError(FormatError):
    def __init__(self, message: str):
        super().__init__(message, code="unsupported_format")


class ExtractionError(FormatError):
    def __init__(self, message: str, *, code: str = "extraction_error"):
        super().__init__(message, code=code)


class RebuildError(FormatError):
    def __init__(self, message: str, *, code: str = "rebuild_error"):
        super().__init__(message, code=code)


class OcrRequiredError(FormatError):
    def __init__(self, message: str):
        super().__init__(message, code="ocr_required")


class OcrUnavailableError(FormatError):
    def __init__(self, message: str):
        super().__init__(message, code="ocr_unavailable")


class DocumentIntegrityError(RebuildError):
    def __init__(self, message: str):
        super().__init__(message, code="integrity_error")


# ---------------------------------------------------------------------------
# Contextes et résultats
# ---------------------------------------------------------------------------


@dataclass
class ExtractResult:
    total_pages: int | None = None
    total_chapters: int | None = None
    images_total: int = 0
    assets_total: int = 0
    warnings: list[str] = field(default_factory=list)
    preview_text: str = ""
    preview_kind: str = "text"
    total_segments: int = 0
    total_characters: int = 0


@dataclass
class RebuildResult:
    integrity: IntegrityReport
    warnings: list[str] = field(default_factory=list)


class SegmentSink:
    """Écrit les segments au fil de l'eau en JSONL et prépare l'aperçu."""

    def __init__(self, path: Path, preview_limit: int = 6, preview_block_chars: int = 300) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = open(path, "w", encoding="utf-8", newline="\n")
        self.preview_limit = preview_limit
        self.preview_block_chars = preview_block_chars
        self.count = 0
        self.total_characters = 0
        self.preview_blocks: list[PreviewBlock] = []

    def add(
        self,
        segment_id: str,
        text: str,
        *,
        locator: dict[str, Any] | None = None,
        label: str | None = None,
        page: int | None = None,
        chapter: int | None = None,
        chapter_title: str | None = None,
        kind: str = "text",
    ) -> Segment | None:
        core = text.strip()
        if not core:
            return None
        segment = Segment(
            id=segment_id,
            text=core,
            locator=locator or {},
            label=label,
            page=page,
            chapter=chapter,
            chapter_title=chapter_title,
            kind=kind,
        )
        self._handle.write(
            json.dumps(
                {
                    "id": segment.id,
                    "text": segment.text,
                    "locator": segment.locator,
                    "label": segment.label,
                    "page": segment.page,
                    "chapter": segment.chapter,
                    "chapter_title": segment.chapter_title,
                    "kind": segment.kind,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        self.count += 1
        self.total_characters += len(core)
        if len(self.preview_blocks) < self.preview_limit:
            snippet = core if len(core) <= self.preview_block_chars else core[: self.preview_block_chars].rstrip() + "…"
            self.preview_blocks.append(PreviewBlock(label=label, text=snippet))
        return segment

    def close(self) -> None:
        if not self._handle.closed:
            self._handle.flush()
            self._handle.close()


@dataclass
class ExtractContext:
    source_path: Path
    work_dir: Path
    source_name: str
    settings: Settings
    sink: SegmentSink
    source_lang: str = "auto"

    def add(self, segment_id: str, text: str, **kwargs: Any) -> Segment | None:
        return self.sink.add(segment_id, text, **kwargs)

    def save_json(self, name: str, data: Any) -> Path:
        path = self.work_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return path

    def load_json(self, name: str) -> Any:
        return json.loads((self.work_dir / name).read_text(encoding="utf-8"))

    def build_result(
        self,
        *,
        summary: str,
        kind: str = "text",
        total_pages: int | None = None,
        total_chapters: int | None = None,
        images_total: int = 0,
        assets_total: int = 0,
        warnings: list[str] | None = None,
    ) -> ExtractResult:
        return ExtractResult(
            total_pages=total_pages,
            total_chapters=total_chapters,
            images_total=images_total,
            assets_total=assets_total,
            warnings=warnings or [],
            preview_text=summary,
            preview_kind=kind,
            total_segments=self.sink.count,
            total_characters=self.sink.total_characters,
        )

    def build_preview(self, summary: str, kind: str = "text", warnings: list[str] | None = None) -> SourcePreview:
        return SourcePreview(
            kind=kind,
            summary=summary,
            total_blocks=self.sink.count,
            total_characters=self.sink.total_characters,
            blocks=list(self.sink.preview_blocks),
            warnings=warnings or [],
        )


@dataclass
class RebuildContext:
    source_path: Path
    work_dir: Path
    output_path: Path
    source_name: str
    settings: Settings
    translations: Mapping[str, str]

    def tr(self, segment_id: str) -> str:
        value = self.translations.get(segment_id)
        if value is None or not str(value).strip():
            raise DocumentIntegrityError(
                f"Traduction manquante pour le bloc « {segment_id} » : reconstruction interrompue."
            )
        return str(value).strip()

    def load_json(self, name: str) -> Any:
        return json.loads((self.work_dir / name).read_text(encoding="utf-8"))

    def save_json(self, name: str, data: Any) -> Path:
        path = self.work_dir / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path


# ---------------------------------------------------------------------------
# Interface des moteurs
# ---------------------------------------------------------------------------


class FormatEngine(ABC):
    format_id: str = ""
    label: str = ""
    description: str = ""
    extensions: tuple[str, ...] = ()
    media_type: str = "application/octet-stream"
    preservation: str = ""

    @abstractmethod
    def extract(self, ctx: ExtractContext) -> ExtractResult:
        raise NotImplementedError

    @abstractmethod
    def rebuild(self, ctx: RebuildContext) -> RebuildResult:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Utilitaires partagés
# ---------------------------------------------------------------------------

_EDGE_WS_RE = re.compile(r"^(\s*)(.*?)(\s*)$", re.DOTALL)


def split_edge_whitespace(text: str) -> tuple[str, str, str]:
    match = _EDGE_WS_RE.match(text)
    assert match is not None
    return match.group(1), match.group(2), match.group(3)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def distribute_translation(original_slots: Sequence[str], translated: str) -> list[str]:
    """Répartit une traduction entre plusieurs `runs`/spans équivalents.

    La concaténation des morceaux renvoyés est exactement `translated` (aucun
    caractère perdu), et les coupures tombent autant que possible au début d'un
    mot, proportionnellement à la longueur des emplacements d'origine.
    """
    count = len(original_slots)
    if count == 0:
        return []
    if count == 1:
        return [translated]
    if not translated:
        return [""] * count

    weights = [max(len(slot), 1 if slot.strip() else 0) for slot in original_slots]
    total_weight = sum(weights)
    if total_weight == 0:
        return [translated] + [""] * (count - 1)

    # Débuts de mots (et fin de chaîne) = coupures autorisées.
    boundaries: list[int] = [0]
    i = 1
    length = len(translated)
    while i < length:
        if not translated[i].isspace() and translated[i - 1].isspace():
            boundaries.append(i)
        i += 1
    if boundaries[-1] != length:
        boundaries.append(length)

    cuts: list[int] = [0]
    cumulative = 0
    for index in range(1, count):
        cumulative += weights[index - 1]
        target = length * (cumulative / total_weight)
        previous_cut = cuts[-1]
        candidates = [b for b in boundaries if b >= previous_cut]
        # Minimise l'écart à la cible ; à égalité, préfère la coupure la plus à droite.
        best = min(candidates, key=lambda b: (abs(b - target), -b))
        cuts.append(best)
    cuts.append(length)

    slices = [translated[cuts[i] : cuts[i + 1]] for i in range(count)]
    # Sécurité : si la cible a produit des coupures identiques, les tranches
    # restent contiguës et la concaténation est exacte.
    assert "".join(slices) == translated
    return slices


def apply_distributed(slots: Sequence[str], translated: str) -> list[str]:
    """Comme `distribute_translation`, en gérant les emplacements vides."""
    translated = translated.strip()
    if translated == "":
        return [""] * len(slots)
    slices = distribute_translation(slots, translated)
    return [piece.strip() if piece.isspace() else piece for piece in slices]
