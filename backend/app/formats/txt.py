"""Moteur TXT : traduction ligne par ligne, mise en page conservée."""

from __future__ import annotations

from pathlib import Path

from app.core.encoding import decode_text
from app.formats.base import (
    DocumentIntegrityError,
    ExtractContext,
    ExtractResult,
    FormatEngine,
    RebuildContext,
    RebuildResult,
    split_edge_whitespace,
)
from app.models import IntegrityReport


def _line_parts(line: str) -> tuple[str, str, str, str]:
    """Retourne (préfixe, cœur, suffixe, fin de ligne)."""
    stripped = line.rstrip("\r\n")
    ending = line[len(stripped) :]
    # Préserve les espaces de début/fin dans le préfixe/suffixe.
    content = stripped.rstrip(" \t")
    suffix = stripped[len(content) :]
    core_after_prefix = content.lstrip(" \t")
    prefix = content[: len(content) - len(core_after_prefix)]
    return prefix, core_after_prefix, suffix, ending


class TxtEngine(FormatEngine):
    format_id = "txt"
    label = "Texte brut"
    description = "Fichier .txt, encodage d'origine préservé (UTF-8, UTF-16, cp1252…)."
    extensions = (".txt",)
    media_type = "text/plain; charset=utf-8"
    preservation = "Lignes, espaces et encodage d'origine conservés"

    def extract(self, ctx: ExtractContext) -> ExtractResult:
        data = ctx.source_path.read_bytes()
        text, encoding = decode_text(data)
        lines = text.splitlines(keepends=True)
        for line_no, line in enumerate(lines):
            prefix, core, suffix, _ = _line_parts(line)
            if not core:
                continue
            ctx.add(
                f"txt:l{line_no:05d}",
                core,
                locator={"line": line_no, "encoding": encoding, "prefix": prefix, "suffix": suffix},
            )
        ctx.save_json("txt_meta.json", {"encoding": encoding, "segment_count": ctx.sink.count})
        return ctx.build_result(
            summary=f"Fichier texte ({encoding.upper()}) · {ctx.sink.count} ligne(s) à traduire",
            kind="text",
            warnings=[] if ctx.sink.count else ["Aucun texte traduisible détecté dans ce fichier."],
        )

    def rebuild(self, ctx: RebuildContext) -> RebuildResult:
        meta = ctx.load_json("txt_meta.json")
        encoding = meta["encoding"]
        text = Path(ctx.source_path).read_bytes().decode(encoding)
        lines = text.splitlines(keepends=True)
        output_lines: list[str] = []
        used = 0
        for line_no, line in enumerate(lines):
            prefix, core, suffix, ending = _line_parts(line)
            if not core:
                output_lines.append(line)
                continue
            translated = ctx.tr(f"txt:l{line_no:05d}")
            output_lines.append(prefix + translated + suffix + ending)
            used += 1
        if used != meta["segment_count"]:
            raise DocumentIntegrityError(
                "Le nombre de lignes reconstruites diffère du nombre extrait."
            )
        output = "".join(output_lines)
        ctx.output_path.parent.mkdir(parents=True, exist_ok=True)
        ctx.output_path.write_bytes(output.encode(encoding))
        return RebuildResult(
            integrity=IntegrityReport(
                verified=True,
                assets_total=0,
                assets_unchanged=0,
                images_total=0,
                images_unchanged=0,
            )
        )
