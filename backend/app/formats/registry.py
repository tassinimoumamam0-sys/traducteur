"""Registre des moteurs de format pris en charge."""

from __future__ import annotations

from pathlib import PurePath

from app.formats.base import FormatEngine, UnsupportedFormatError
from app.formats.docx import DocxEngine
from app.formats.epub import EpubEngine
from app.formats.html import HtmlEngine
from app.formats.markdown import MarkdownEngine
from app.formats.odt import OdtEngine
from app.formats.pdf import PdfEngine
from app.formats.rtf import RtfEngine
from app.formats.txt import TxtEngine

_ENGINES: tuple[FormatEngine, ...] = (
    PdfEngine(),
    DocxEngine(),
    EpubEngine(),
    OdtEngine(),
    RtfEngine(),
    HtmlEngine(),
    MarkdownEngine(),
    TxtEngine(),
)


class FormatRegistry:
    def __init__(self, engines: tuple[FormatEngine, ...] = _ENGINES) -> None:
        self._by_id: dict[str, FormatEngine] = {}
        self._by_ext: dict[str, FormatEngine] = {}
        for engine in engines:
            self._by_id[engine.format_id] = engine
            for ext in engine.extensions:
                self._by_ext[ext.lower()] = engine

    def for_filename(self, filename: str) -> FormatEngine:
        if not filename or "." not in filename:
            raise UnsupportedFormatError(
                "Impossible d'identifier le format du fichier (extension absente). "
                f"Extensions prises en charge : {', '.join(self.extensions())}."
            )
        ext = PurePath(filename).suffix.lower()
        # .markdown est déclaré par le moteur Markdown ; normalisation des alias.
        if ext == ".markdown":
            ext = ".md"
        engine = self._by_ext.get(ext)
        if engine is None:
            raise UnsupportedFormatError(
                f"Le format « {ext} » n'est pas pris en charge. "
                f"Extensions acceptées : {', '.join(self.extensions())}."
            )
        return engine

    def by_id(self, format_id: str) -> FormatEngine:
        engine = self._by_id.get(format_id)
        if engine is None:
            raise UnsupportedFormatError(f"Format inconnu : {format_id}.")
        return engine

    def engines(self) -> list[FormatEngine]:
        return list(_ENGINES)

    def extensions(self) -> list[str]:
        return sorted(self._by_ext.keys())

    def describe(self) -> list[dict]:
        return [
            {
                "format_id": e.format_id,
                "label": e.label,
                "description": e.description,
                "extensions": list(e.extensions),
                "media_type": e.media_type,
                "preservation": e.preservation,
            }
            for e in _ENGINES
        ]


registry = FormatRegistry()

SUPPORTED_EXTENSIONS: tuple[str, ...] = tuple(
    ext for ext in registry.extensions() if ext != ".markdown"
)
