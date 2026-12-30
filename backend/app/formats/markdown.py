"""Moteur Markdown : traduction du prose, syntaxe et images préservées.

Le fichier est analysé ligne par ligne avec un état de blocs (front matter,
blocs de code clôturés, commentaires HTML, balises script/style). Chaque ligne
active est découpée en préfixe de bloc (`# `, `> `, `- `, `1. `…), jetons
protégés (images, URLs, code inline, balises, emphases, tableaux…) et fragments
de texte traduisibles. La reconstruction rejoue exactement le même analyseur.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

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

_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
_HR_RE = re.compile(r"^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$")
_SETEXT_RE = re.compile(r"^\s{0,3}(?:=+|-+)\s*$")
_REFDEF_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s+\S+")
_TABLE_DELIM_RE = re.compile(
    r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$|^\s*\|\s*:?-{3,}:?\s*\|\s*$"
)
_BLOCKQUOTE_RE = re.compile(r"^\s{0,3}>\s?")
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})(?:[ \t]+|$)")
_LIST_RE = re.compile(r"^\s{0,3}(?:[-+*]|\d{1,9}[.)])(?:[ \t]+|$)(?:\[[ xX]\][ \t]+)?")
_SCRIPT_OPEN_RE = re.compile(r"<(script|style)\b", re.IGNORECASE)
_HTML_COMMENT_OPEN = "<!--"
_HTML_COMMENT_CLOSE = "-->"


@dataclass
class InlineToken:
    kind: str  # "text" ou "protected"
    value: str


@dataclass
class LinePlan:
    index: int
    content: str
    ending: str
    translatable: bool = False
    prefix: str = ""
    rest: str = ""
    is_heading: bool = False


def _split_block_prefix(line: str) -> tuple[str, str, bool]:
    """Sépare les marqueurs de bloc en tête de ligne. Retourne (préfixe, reste, est_titre)."""
    prefix = ""
    rest = line
    is_heading = False
    for _ in range(8):
        matched = False
        for pattern, heading in ((_BLOCKQUOTE_RE, False), (_HEADING_RE, True), (_LIST_RE, False)):
            m = pattern.match(rest)
            if m and m.end() > 0:
                candidate = m.group(0)
                # Évite de confondre une ligne de séparation avec une puce.
                if pattern is _LIST_RE and _HR_RE.match(rest):
                    continue
                prefix += candidate
                rest = rest[m.end() :]
                is_heading = is_heading or heading
                matched = True
                break
        if not matched:
            break
    return prefix, rest, is_heading


def plan_lines(text: str) -> list[LinePlan]:
    raw_lines = text.splitlines(keepends=True)
    plans: list[LinePlan] = []
    n = len(raw_lines)
    skip_indices: set[int] = set()
    front_matter_end = -1

    # Front matter YAML/TOML en tout début de document.
    if n > 0 and raw_lines[0].rstrip("\r\n").strip() in {"---", "+++"}:
        marker = raw_lines[0].rstrip("\r\n").strip()
        closing = {"---": {"---", "..."}, "+++": {"+++"}}[marker]
        for j in range(1, n):
            if raw_lines[j].rstrip("\r\n").strip() in closing:
                front_matter_end = j
                break
        if front_matter_end > 0:
            skip_indices.update(range(0, front_matter_end + 1))

    in_fence: tuple[str, int] | None = None
    html_skip_tag: str | None = None
    in_html_comment = False

    for idx, raw in enumerate(raw_lines):
        content = raw.rstrip("\r\n")
        ending = raw[len(content) :]
        plan = LinePlan(index=idx, content=content, ending=ending)
        plans.append(plan)

        if idx in skip_indices:
            if idx == 0 and front_matter_end > 0:
                pass
            continue

        # Blocs de code clôturés.
        fence_match = _FENCE_OPEN_RE.match(content)
        if in_fence is not None:
            char, length = in_fence
            if fence_match and fence_match.group(1)[0] == char and len(fence_match.group(1)) >= length:
                if fence_match.group(2).strip() == "":
                    in_fence = None
            continue
        if fence_match:
            marker = fence_match.group(1)
            if not (marker[0] == "`" and "`" in fence_match.group(2)):
                in_fence = (marker[0], len(marker))
                continue

        # Commentaires HTML bruts.
        if in_html_comment:
            if _HTML_COMMENT_CLOSE in content:
                in_html_comment = False
            continue
        if _HTML_COMMENT_OPEN in content:
            after = content.split(_HTML_COMMENT_OPEN, 1)[1]
            if _HTML_COMMENT_CLOSE not in after:
                in_html_comment = True
            # La portion visible avant/après le commentaire est rare : par prudence,
            # on ne traduit pas cette ligne (le commentaire reste strictement intact).
            continue

        # Blocs script/style bruts.
        if html_skip_tag is not None:
            if re.search(rf"</{html_skip_tag}\s*>", content, re.IGNORECASE):
                html_skip_tag = None
            continue
        tag_match = _SCRIPT_OPEN_RE.search(content)
        if tag_match and not re.search(rf"</{tag_match.group(1)}\s*>", content, re.IGNORECASE):
            html_skip_tag = tag_match.group(1).lower()
            continue

        stripped = content.strip()
        if not stripped:
            continue
        if _HR_RE.match(content) or _REFDEF_RE.match(content) or _TABLE_DELIM_RE.match(content):
            continue
        if _SETEXT_RE.match(content):
            continue

        prefix, rest, is_heading = _split_block_prefix(content)
        if not rest.strip():
            continue
        plan.translatable = True
        plan.prefix = prefix
        plan.rest = rest
        plan.is_heading = is_heading

    return plans


def _find_matching(text: str, start: int, open_char: str, close_char: str) -> int:
    """Index du délimiteur fermant correspondant, en gérant l'imbrication et `\\`."""
    depth = 1
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if open_char != close_char and ch == open_char:
            depth += 1
        elif ch == close_char:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


_PUNCT = set(r"""!"#$%&'()*+,-./:;<=>?@[\]^_`{|}~""")
_IDENT_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_ENTITY_RE = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]+);")
_FOOTNOTE_RE = re.compile(r"\[\^[^\]]+\]")


def scan_inline(text: str) -> list[InlineToken]:
    """Découpe une ligne inline en texte traduisible et jetons Markdown protégés."""
    tokens: list[InlineToken] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            value = "".join(buffer)
            if tokens and tokens[-1].kind == "text":
                tokens[-1].value += value
            else:
                tokens.append(InlineToken("text", value))
            buffer.clear()

    def protect(value: str) -> None:
        flush()
        if tokens and tokens[-1].kind == "protected":
            tokens[-1].value += value
        else:
            tokens.append(InlineToken("protected", value))

    def emit_all(sub_tokens: list[InlineToken]) -> None:
        for sub in sub_tokens:
            if sub.kind == "protected":
                protect(sub.value)
            else:
                buffer.append(sub.value)
                flush()

    i = 0
    n = len(text)
    while i < n:
        ch = text[i]

        # Échappement Markdown.
        if ch == "\\" and i + 1 < n and text[i + 1] in _PUNCT:
            protect(text[i : i + 2])
            i += 2
            continue

        # Code inline (simple ou multiples backticks).
        if ch == "`":
            run_end = i
            while run_end < n and text[run_end] == "`":
                run_end += 1
            run = run_end - i
            close = text.find("`" * run, run_end)
            if close != -1:
                protect(text[i : close + run])
                i = close + run
            else:
                protect(text[i:run_end])
                i = run_end
            continue

        # Images Markdown : bloc protégé en entier (y compris texte alternatif).
        if ch == "!" and i + 1 < n and text[i + 1] == "[":
            close_alt = _find_matching(text, i + 2, "[", "]")
            if close_alt != -1 and close_alt + 1 < n:
                nxt = text[close_alt + 1]
                if nxt == "(":
                    close_dest = _find_matching(text, close_alt + 2, "(", ")")
                    if close_dest != -1:
                        protect(text[i : close_dest + 1])
                        i = close_dest + 1
                        continue
                if nxt == "[":
                    close_ref = text.find("]", close_alt + 2)
                    if close_ref != -1:
                        protect(text[i : close_ref + 1])
                        i = close_ref + 1
                        continue
            buffer.append(ch)
            i += 1
            continue

        # Liens Markdown : on traduit le libellé, on protège la destination.
        if ch == "[":
            fn = _FOOTNOTE_RE.match(text, i)
            if fn:
                protect(fn.group(0))
                i = fn.end()
                continue
            close_label = _find_matching(text, i + 1, "[", "]")
            if close_label != -1 and close_label + 1 < n:
                nxt = text[close_label + 1]
                suffix_end = -1
                if nxt == "(":
                    close_dest = _find_matching(text, close_label + 2, "(", ")")
                    if close_dest != -1:
                        suffix_end = close_dest + 1
                elif nxt == "[":
                    close_ref = text.find("]", close_label + 2)
                    if close_ref != -1:
                        suffix_end = close_ref + 1
                if suffix_end != -1:
                    protect("[")
                    emit_all(scan_inline(text[i + 1 : close_label]))
                    protect(text[close_label:suffix_end])
                    i = suffix_end
                    continue
            protect("[")
            i += 1
            continue

        # Balises HTML / autolinks.
        if ch == "<":
            close = text.find(">", i + 1)
            if close != -1 and not any(c in text[i:close] for c in "\n\r"):
                inner = text[i + 1 : close]
                if inner.startswith(("!", "/", "?")) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*(?::|[\s/>]|$)", inner):
                    protect(text[i : close + 1])
                    i = close + 1
                    continue
            buffer.append(ch)
            i += 1
            continue

        # Entités HTML.
        if ch == "&":
            ent = _ENTITY_RE.match(text, i)
            if ent:
                protect(ent.group(0))
                i = ent.end()
                continue
            buffer.append(ch)
            i += 1
            continue

        # URLs nues.
        if ch in "hH" and text[i : i + 4].lower() == "http":
            url_match = re.match(r"https?://[^\s<>]+", text[i:], re.IGNORECASE)
            if url_match:
                protect(url_match.group(0))
                i += url_match.end()
                continue

        # Identifiants snake_case et e-mails (avant de traiter « _ » comme emphase).
        if ch.isalnum():
            ident = _IDENT_RE.match(text, i)
            if ident:
                protect(ident.group(0))
                i = ident.end()
                continue
            email = _EMAIL_RE.match(text, i)
            if email:
                protect(email.group(0))
                i = email.end()
                continue

        # Marqueurs d'emphase, de code, de tableau, de titre.
        if ch in "*_~`|#":
            j = i
            while j < n and text[j] == ch:
                j += 1
            protect(text[i:j])
            i = j
            continue

        buffer.append(ch)
        i += 1

    flush()
    return tokens


class MarkdownEngine(FormatEngine):
    format_id = "md"
    label = "Markdown"
    description = "Fichier .md : titres, listes, tableaux, liens et blocs de code préservés."
    extensions = (".md", ".markdown")
    media_type = "text/markdown; charset=utf-8"
    preservation = "Syntaxe Markdown, blocs de code, URLs et images inchangés"

    def extract(self, ctx: ExtractContext) -> ExtractResult:
        data = ctx.source_path.read_bytes()
        text, encoding = decode_text(data)
        plans = plan_lines(text)
        chapter_index = 0
        chapter_title: str | None = None
        heading_count = 0
        for plan in plans:
            if not plan.translatable:
                continue
            tokens = scan_inline(plan.rest)
            # Un titre ouvre un nouveau chapitre : son libellé doit être connu
            # avant d'étiqueter les segments de la ligne.
            if plan.is_heading:
                heading_count += 1
                chapter_index = heading_count
                heading_cores = []
                for token in tokens:
                    if token.kind == "text":
                        _, core, _ = split_edge_whitespace(token.value)
                        if core:
                            heading_cores.append(core)
                chapter_title = " ".join(heading_cores).strip() or f"Section {heading_count}"
            ordinal = 0
            for token in tokens:
                if token.kind != "text":
                    continue
                prefix, core, suffix = split_edge_whitespace(token.value)
                if not core:
                    continue
                ctx.add(
                    f"md:l{plan.index:05d}:t{ordinal:03d}",
                    core,
                    locator={
                        "line": plan.index,
                        "ordinal": ordinal,
                        "prefix": prefix,
                        "suffix": suffix,
                        "encoding": encoding,
                    },
                    label=chapter_title,
                    chapter=chapter_index or None,
                    chapter_title=chapter_title,
                )
                ordinal += 1
        ctx.save_json(
            "md_meta.json",
            {
                "encoding": encoding,
                "segment_count": ctx.sink.count,
                "total_chapters": heading_count or None,
            },
        )
        return ctx.build_result(
            summary=f"Markdown ({encoding.upper()}) · {ctx.sink.count} fragment(s), {heading_count} titre(s)",
            kind="markdown",
            total_chapters=heading_count or None,
        )

    def rebuild(self, ctx: RebuildContext) -> RebuildResult:
        meta = ctx.load_json("md_meta.json")
        encoding = meta["encoding"]
        text = ctx.source_path.read_bytes().decode(encoding)
        plans = plan_lines(text)
        out: list[str] = []
        used = 0
        for plan in plans:
            if not plan.translatable:
                out.append(plan.content + plan.ending)
                continue
            tokens = scan_inline(plan.rest)
            ordinal = 0
            pieces: list[str] = []
            for token in tokens:
                if token.kind == "protected":
                    pieces.append(token.value)
                    continue
                prefix, core, suffix = split_edge_whitespace(token.value)
                if not core:
                    pieces.append(token.value)
                    continue
                translated = ctx.tr(f"md:l{plan.index:05d}:t{ordinal:03d}")
                ordinal += 1
                used += 1
                pieces.append(prefix + translated + suffix)
            out.append(plan.prefix + "".join(pieces) + plan.ending)
        if used != meta["segment_count"]:
            raise DocumentIntegrityError(
                "La structure Markdown reconstruite ne correspond pas au document extrait."
            )
        ctx.output_path.write_bytes("".join(out).encode(encoding))
        return RebuildResult(integrity=IntegrityReport(verified=True))
