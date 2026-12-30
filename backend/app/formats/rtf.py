"""Moteur RTF : traduction des flux de texte visibles, contrôles intacts.

Le parseur reconnaît les groupes RTF, les mots de contrôle, les échappements
hexadécimaux (`\\'e9`) et Unicode (`\\u233?`), la table de codes (`\\ansicpg`),
les données binaires (`\\bin`) et les destinations non visibles (tables de
polices/couleurs/styles, images `\\pict`, `\\*`, instructions de champs…).
Seuls les segments de texte visibles sont remplacés ; toute la structure RTF
(styles, sauts, tableaux, images hexadécimales) reste octet pour octet.
"""

from __future__ import annotations

import codecs
import re
import struct
from dataclasses import dataclass, field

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

_SKIP_DESTINATIONS = {
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "listtable",
    "listoverridetable", "revtbl", "rsidtbl", "generator", "xmlnstbl", "themedata",
    "colorschememapping", "latentstyles", "datastore", "fldinst", "filetbl",
    "pgdsctbl", "nonshppict", "template", "mmathPr", "mmath",
}

_LITERAL_SYMBOLS = {
    "\\": "\\",
    "{": "{",
    "}": "}",
    "~": "\u00a0",
    "_": "\u2011",
}


@dataclass
class Tok:
    kind: str  # open, close, word, symbol, hex, text, binary
    raw: str
    start: int
    end: int
    name: str = ""
    param: int | None = None
    value: int = 0


@dataclass
class Frame:
    skip: bool = False
    uc: int = 1
    at_start: bool = True


@dataclass
class RawSlot:
    start: int
    end: int
    parts: list[tuple[str, object]] = field(default_factory=list)

    def decode(self, encoding: str) -> str:
        chunks: list[str] = []
        byte_buffer = bytearray()

        def flush() -> None:
            if byte_buffer:
                chunks.append(bytes(byte_buffer).decode(encoding, errors="replace"))
                byte_buffer.clear()

        for kind, value in self.parts:
            if kind == "bytes":
                byte_buffer.extend(value)  # type: ignore[arg-type]
            else:
                flush()
                chunks.append(str(value))
        flush()
        text = "".join(chunks)
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
            text = _combine_surrogates(text)
        return text


def _combine_surrogates(text: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        code = ord(ch)
        if 0xD800 <= code <= 0xDBFF and i + 1 < len(text):
            low = ord(text[i + 1])
            if 0xDC00 <= low <= 0xDFFF:
                out.append(chr(0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)))
                i += 2
                continue
        if 0xD800 <= code <= 0xDFFF:
            out.append("\ufffd")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def lex_rtf(text: str) -> list[Tok]:
    tokens: list[Tok] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "{":
            tokens.append(Tok("open", ch, i, i + 1))
            i += 1
            continue
        if ch == "}":
            tokens.append(Tok("close", ch, i, i + 1))
            i += 1
            continue
        if ch == "\\":
            start = i
            if i + 1 >= n:
                tokens.append(Tok("symbol", "\\", i, i + 1))
                i += 1
                continue
            nxt = text[i + 1]
            if nxt.isalpha():
                j = i + 1
                while j < n and text[j].isalpha():
                    j += 1
                name = text[i + 1 : j]
                sign = 1
                param: int | None = None
                if j < n and text[j] == "-":
                    sign = -1
                    j += 1
                if j < n and text[j].isdigit():
                    k = j
                    while k < n and text[k].isdigit():
                        k += 1
                    param = sign * int(text[j:k])
                    j = k
                if j < n and text[j] == " ":
                    j += 1
                tokens.append(Tok("word", text[start:j], start, j, name=name, param=param))
                i = j
                if name == "bin" and param and param > 0:
                    bin_end = min(n, i + param)
                    tokens.append(Tok("binary", text[i:bin_end], i, bin_end))
                    i = bin_end
                continue
            if nxt == "'":
                if i + 3 < n and re.fullmatch(r"[0-9a-fA-F]{2}", text[i + 2 : i + 4]):
                    raw = text[i : i + 4]
                    tokens.append(Tok("hex", raw, i, i + 4, value=int(raw[2:], 16)))
                    i += 4
                    continue
                tokens.append(Tok("symbol", text[i : i + 2], i, i + 2))
                i += 2
                continue
            if nxt in "\r\n":
                j = i + 1
                if text[j] == "\r" and j + 1 < n and text[j + 1] == "\n":
                    j += 2
                else:
                    j += 1
                tokens.append(Tok("word", text[i:j], i, j, name="par", param=None))
                i = j
                continue
            tokens.append(Tok("symbol", text[i : i + 2], i, i + 2, name=nxt))
            i += 2
            continue
        j = i
        while j < n and text[j] not in "\\{}":
            j += 1
        tokens.append(Tok("text", text[i:j], i, j))
        i = j
    return tokens


def _find_encoding(tokens: list[Tok]) -> str:
    for tok in tokens:
        if tok.kind == "word" and tok.name == "ansicpg" and tok.param:
            candidate = "utf-8" if tok.param == 65001 else f"cp{tok.param}"
            try:
                codecs.lookup(candidate)
                return candidate
            except LookupError:
                pass
    return "cp1252"


def extract_slots(text: str) -> tuple[list[RawSlot], str]:
    tokens = lex_rtf(text)
    encoding = _find_encoding(tokens)
    stack: list[Frame] = [Frame(skip=False, uc=1, at_start=False)]
    slots: list[RawSlot] = []
    current: RawSlot | None = None
    pending_skip = 0

    def skipping() -> bool:
        return any(frame.skip for frame in stack)

    def close_slot() -> None:
        nonlocal current
        if current is not None:
            if current.parts:
                slots.append(current)
            current = None

    def append_bytes(data: bytes, raw_start: int, raw_end: int) -> None:
        nonlocal current
        if not data:
            return
        if current is None:
            current = RawSlot(raw_start, raw_end)
        elif current.end != raw_start:
            close_slot()
            current = RawSlot(raw_start, raw_end)
        else:
            current.end = raw_end
        current.parts.append(("bytes", data))

    def append_unicode(ch: str, raw_start: int, raw_end: int) -> None:
        nonlocal current
        if current is None:
            current = RawSlot(raw_start, raw_end)
        elif current.end != raw_start:
            close_slot()
            current = RawSlot(raw_start, raw_end)
        else:
            current.end = raw_end
        current.parts.append(("unicode", ch))

    def extend_current(raw_end: int) -> None:
        nonlocal current
        if current is not None:
            current.end = raw_end

    for tok in tokens:
        frame = stack[-1]
        if tok.kind == "open":
            close_slot()
            stack.append(Frame(skip=False, uc=frame.uc, at_start=True))
            pending_skip = 0
            continue
        if tok.kind == "close":
            close_slot()
            if len(stack) > 1:
                stack.pop()
            pending_skip = 0
            continue

        if tok.kind == "word":
            name = tok.name
            if name == "uc" and not skipping():
                close_slot()
                stack[-1].uc = max(0, tok.param or 0)
                frame = stack[-1]
            if tok.kind == "word" and frame.at_start:
                if name in _SKIP_DESTINATIONS:
                    frame.skip = True
                if name != "uc":
                    frame.at_start = False
            if name == "u" and not skipping():
                # Unicode RTF : \uN (16 bits signé), suivi de `uc` caractères de repli.
                # On ne ferme pas le slot courant : les paires de substitution
                # consécutives (\u-10179?\u-8704?) doivent rester solidaires.
                code = (tok.param or 0) & 0xFFFF
                append_unicode(chr(code), tok.start, tok.end)
                pending_skip = frame.uc
            else:
                close_slot()
                pending_skip = 0
            continue

        if tok.kind == "symbol":
            name = tok.name
            if name == "*":
                close_slot()
                if frame.at_start:
                    frame.skip = True
                    frame.at_start = False
                pending_skip = 0
                continue
            if skipping():
                close_slot()
                pending_skip = 0
                continue
            if name == "-":
                # Césure conditionnelle : invisible, non traduite.
                close_slot()
                pending_skip = 0
                continue
            if name in _LITERAL_SYMBOLS:
                if pending_skip > 0:
                    pending_skip -= 1
                    extend_current(tok.end)
                    frame.at_start = False
                    continue
                close_slot()
                value = _LITERAL_SYMBOLS[name]
                if name in {"~", "_"}:
                    append_unicode(value, tok.start, tok.end)
                else:
                    append_bytes(value.encode(encoding, errors="replace"), tok.start, tok.end)
                frame.at_start = False
            else:
                close_slot()
                pending_skip = 0
            continue

        if tok.kind == "binary":
            close_slot()
            pending_skip = 0
            continue

        if tok.kind == "hex":
            if skipping():
                close_slot()
                pending_skip = 0
                continue
            frame.at_start = False
            if pending_skip > 0:
                pending_skip -= 1
                extend_current(tok.end)
                continue
            if current is None or current.end != tok.start:
                close_slot()
            append_bytes(bytes([tok.value]), tok.start, tok.end)
            continue

        if tok.kind == "text":
            if skipping():
                close_slot()
                pending_skip = 0
                continue
            cleaned = tok.raw.replace("\r", "").replace("\n", "")
            if not cleaned:
                continue
            if cleaned.strip():
                frame.at_start = False
            offset = 0
            if pending_skip > 0:
                consume = min(pending_skip, len(cleaned))
                pending_skip -= consume
                # Étend le slot courant sur le caractère de repli (à retirer).
                raw_consumed = _raw_end_after_chars(tok.raw, consume)
                extend_current(tok.start + raw_consumed)
                cleaned = cleaned[consume:]
                offset = raw_consumed
                if not cleaned:
                    continue
            # Les sauts de ligne du balisage RTF sont ignorés.
            data = cleaned.encode(encoding, errors="replace")
            append_bytes(data, tok.start + offset, tok.end)
            continue

    close_slot()
    return slots, encoding


def _raw_end_after_chars(raw: str, count: int) -> int:
    seen = 0
    for idx, ch in enumerate(raw):
        if ch in "\r\n":
            continue
        seen += 1
        if seen >= count:
            return idx + 1
    return len(raw)


def decode_slots(text: str) -> tuple[list[tuple[int, int, str]], str]:
    slots, encoding = extract_slots(text)
    return [(slot.start, slot.end, slot.decode(encoding)) for slot in slots], encoding


def encode_rtf(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            out.append("\\line ")
            continue
        if ch == "\t":
            out.append("\\tab ")
            continue
        if ch in "\\{}":
            out.append("\\" + ch)
            continue
        code = ord(ch)
        if 32 <= code < 127:
            out.append(ch)
            continue
        if code > 0xFFFF:
            code -= 0x10000
            units = [0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)]
        else:
            units = [code]
        for unit in units:
            signed = unit - 0x10000 if unit > 0x7FFF else unit
            out.append(f"\\u{signed}?")
    return "".join(out)


class RtfEngine(FormatEngine):
    format_id = "rtf"
    label = "RTF"
    description = "Document .rtf : contrôles de style, tableaux et images \\pict conservés."
    extensions = (".rtf",)
    media_type = "application/rtf"
    preservation = "Mots de contrôle RTF et données d'images strictement inchangés"

    def extract(self, ctx: ExtractContext) -> ExtractResult:
        text = ctx.source_path.read_bytes().decode("latin-1")
        slots, encoding = decode_slots(text)
        ordinal = 0
        for start, end, decoded in slots:
            prefix, core, suffix = split_edge_whitespace(decoded)
            if not core:
                continue
            ctx.add(
                f"rtf:t{ordinal:05d}",
                core,
                locator={"token": ordinal, "start": start, "end": end},
            )
            ordinal += 1
        ctx.save_json("rtf_meta.json", {"encoding": encoding, "segment_count": ctx.sink.count})
        if not ctx.sink.count:
            return ctx.build_result(
                summary="Document RTF · aucun texte visible détecté",
                kind="rtf",
                warnings=["Aucun texte visible n'a été trouvé dans ce document RTF."],
            )
        return ctx.build_result(
            summary=f"Document RTF · {ctx.sink.count} segment(s) de texte, images et styles intacts",
            kind="rtf",
        )

    def rebuild(self, ctx: RebuildContext) -> RebuildResult:
        meta = ctx.load_json("rtf_meta.json")
        text = ctx.source_path.read_bytes().decode("latin-1")
        slots, _encoding = decode_slots(text)
        out: list[str] = []
        cursor = 0
        ordinal = 0
        used = 0
        for start, end, decoded in slots:
            prefix, core, suffix = split_edge_whitespace(decoded)
            if not core:
                continue
            translated = ctx.tr(f"rtf:t{ordinal:05d}")
            ordinal += 1
            out.append(text[cursor:start])
            # Les sauts de ligne du balisage RTF situés aux bords du slot sont
            # ignorés au décodage mais servent de délimiteurs (ex. « \par\nCaf »).
            # On les restitue tels quels pour ne jamais coller un texte traduit
            # à un mot de contrôle (« \parFR » serait lu comme un contrôle inconnu).
            raw_slot = text[start:end]
            lead_len = len(raw_slot) - len(raw_slot.lstrip("\r\n"))
            trail_len = len(raw_slot) - len(raw_slot.rstrip("\r\n"))
            encoded = (
                raw_slot[:lead_len]
                + encode_rtf(prefix + translated + suffix)
                + (raw_slot[len(raw_slot) - trail_len :] if trail_len else "")
            )
            out.append(encoded)
            cursor = end
            used += 1
        out.append(text[cursor:])
        if used != meta["segment_count"]:
            raise DocumentIntegrityError(
                "La structure RTF reconstruite ne correspond pas au document extrait."
            )
        ctx.output_path.write_bytes("".join(out).encode("latin-1"))
        return RebuildResult(integrity=IntegrityReport(verified=True))
