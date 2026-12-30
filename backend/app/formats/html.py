"""Moteur HTML : nœuds texte et attributs alt/title, balises et images intactes."""

from __future__ import annotations

from app.core.encoding import decode_text
from app.core.html_dom import extract_html, rebuild_html
from app.formats.base import (
    DocumentIntegrityError,
    ExtractContext,
    ExtractResult,
    FormatEngine,
    RebuildContext,
    RebuildResult,
)
from app.models import IntegrityReport


class HtmlEngine(FormatEngine):
    format_id = "html"
    label = "HTML"
    description = "Page ou fragment .html/.htm : balises, scripts, styles et images conservés."
    extensions = (".html", ".htm")
    media_type = "text/html; charset=utf-8"
    preservation = "Structure HTML, script/style et chemins d'images inchangés"

    def extract(self, ctx: ExtractContext) -> ExtractResult:
        data = ctx.source_path.read_bytes()
        html, encoding = decode_text(data)

        def add(segment_id: str, core: str) -> None:
            ctx.add(segment_id, core, locator={"encoding": encoding})

        extract_html(html, add, "html")
        ctx.save_json("html_meta.json", {"encoding": encoding, "segment_count": ctx.sink.count})
        return ctx.build_result(
            summary=f"Document HTML ({encoding.upper()}) · {ctx.sink.count} bloc(s) de texte",
            kind="html",
        )

    def rebuild(self, ctx: RebuildContext) -> RebuildResult:
        meta = ctx.load_json("html_meta.json")
        encoding = meta["encoding"]
        html = ctx.source_path.read_bytes().decode(encoding)
        rebuilt, used = rebuild_html(html, ctx.tr, "html")
        if used != meta["segment_count"]:
            raise DocumentIntegrityError(
                "La structure HTML reconstruite ne correspond pas au document extrait."
            )
        ctx.output_path.write_bytes(rebuilt.encode(encoding))
        return RebuildResult(integrity=IntegrityReport(verified=True))
