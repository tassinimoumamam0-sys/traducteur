"""Découpage sans perte du texte en pièces, lots et flux JSONL.

Garanties vérifiées par les tests :
- chaque caractère du texte d'un segment se retrouve dans exactement une pièce
  ou dans un séparateur adjacent (les séparateurs sont conservés tels quels) ;
- la concaténation `pièce + séparateur` dans l'ordre restitue le texte original ;
- aucun lot ne dépasse `max_chars` caractères ;
- les lots ne mélangent jamais deux pages ou deux chapitres.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

_SENTENCE_END_RE = re.compile(r"[.!?…。！？][\"'»”’)\]]*$")
_WS_RE = re.compile(r"\s+")


class ChunkIntegrityError(Exception):
    """Un fragment attendu est absent ou vide dans les traductions."""


@dataclass(frozen=True)
class Segment:
    """Bloc de texte source extrait d'un document."""

    id: str
    text: str
    locator: dict[str, Any] = field(default_factory=dict)
    label: str | None = None
    page: int | None = None
    chapter: int | None = None
    chapter_title: str | None = None
    kind: str = "text"


@dataclass(frozen=True)
class Piece:
    id: str
    segment_id: str
    text: str
    separator: str
    part_index: int = 0
    page: int | None = None
    chapter: int | None = None
    chapter_title: str | None = None
    label: str | None = None


@dataclass
class Chunk:
    index: int
    pieces: list[Piece]
    page: int | None = None
    chapter: int | None = None
    chapter_title: str | None = None
    label: str | None = None

    @property
    def chars(self) -> int:
        return sum(len(piece.text) for piece in self.pieces)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "page": self.page,
            "chapter": self.chapter,
            "chapter_title": self.chapter_title,
            "label": self.label,
            "chars": self.chars,
            "pieces": [
                {
                    "id": p.id,
                    "segment_id": p.segment_id,
                    "text": p.text,
                    "separator": p.separator,
                    "part_index": p.part_index,
                }
                for p in self.pieces
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Chunk":
        return cls(
            index=int(data["index"]),
            page=data.get("page"),
            chapter=data.get("chapter"),
            chapter_title=data.get("chapter_title"),
            label=data.get("label"),
            pieces=[
                Piece(
                    id=str(p["id"]),
                    segment_id=str(p["segment_id"]),
                    text=str(p["text"]),
                    separator=str(p.get("separator", "")),
                    part_index=int(p.get("part_index", 0)),
                    page=data.get("page"),
                    chapter=data.get("chapter"),
                    chapter_title=data.get("chapter_title"),
                    label=data.get("label"),
                )
                for p in data["pieces"]
            ],
        )


@dataclass
class ChunkMeta:
    index: int
    chars: int
    piece_count: int
    page: int | None = None
    chapter: int | None = None
    chapter_title: str | None = None
    label: str | None = None


@dataclass
class ChunkIndex:
    total_chunks: int
    total_pieces: int
    total_segments: int
    total_characters: int
    chunks: list[ChunkMeta]
    offsets: list[int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_chunks": self.total_chunks,
            "total_pieces": self.total_pieces,
            "total_segments": self.total_segments,
            "total_characters": self.total_characters,
            "chunks": [meta.__dict__ for meta in self.chunks],
            "offsets": self.offsets,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChunkIndex":
        return cls(
            total_chunks=int(data["total_chunks"]),
            total_pieces=int(data["total_pieces"]),
            total_segments=int(data["total_segments"]),
            total_characters=int(data["total_characters"]),
            chunks=[ChunkMeta(**meta) for meta in data["chunks"]],
            offsets=[int(x) for x in data["offsets"]],
        )


def _split_once(text: str, max_chars: int) -> tuple[str, str, str]:
    """Coupe `text` en (pièce gauche, séparateur, reste droit).

    Préfère une fin de phrase, puis un saut de ligne, puis un espace. En dernier
    recours, coupe à `max_chars` sans jamais perdre de caractère.
    """
    if len(text) <= max_chars:
        return text, "", ""

    min_pos = max(1, int(max_chars * 0.35))
    best_sentence: tuple[int, int] | None = None
    best_line: tuple[int, int] | None = None
    best_word: tuple[int, int] | None = None
    any_word: tuple[int, int] | None = None

    for match in _WS_RE.finditer(text):
        left = text[: match.start()]
        if not left:
            continue
        if len(left) > max_chars:
            break
        right = text[match.end() :]
        if not right:
            continue
        candidate = (match.start(), match.end())
        any_word = candidate
        if len(left) < min_pos:
            continue
        if _SENTENCE_END_RE.search(left):
            best_sentence = candidate
        elif "\n" in match.group(0) or "\r" in match.group(0):
            best_line = candidate
        else:
            best_word = candidate

    chosen = best_sentence or best_line or best_word or any_word
    if chosen is not None:
        start, end = chosen
        left = text[:start]
        separator = text[start:end]
        right = text[end:]
        # `\s+` est gourmand : left ne finit pas par un espace et right n'en commence pas.
        return left, separator, right

    # Aucun séparateur exploitable : coupe franche, en déplaçant les espaces
    # résiduels dans le séparateur pour conserver l'invariance.
    left_raw = text[:max_chars]
    right_raw = text[max_chars:]
    left = left_raw.rstrip()
    if not left:
        # Cas pathologique : texte commençant par plus de `max_chars` espaces.
        # On garde une pièce non vide minimale.
        stripped = right_raw.lstrip()
        ws_len = len(right_raw) - len(stripped)
        return right_raw[:1], right_raw[1 : 1 + ws_len], right_raw[1 + ws_len :]
    sep_tail = left_raw[len(left) :]
    stripped_right = right_raw.lstrip()
    sep_head = right_raw[: len(right_raw) - len(stripped_right)]
    if not stripped_right:
        # Le reste n'était que des espaces : on les considère comme séparateur final.
        return left, sep_tail + sep_head, ""
    return left, sep_tail + sep_head, stripped_right


def split_segment_text(text: str, max_chars: int) -> list[tuple[str, str]]:
    """Découpe le texte d'un segment en pièces (texte, séparateur après).

    Invariant : `"".join(piece + sep for piece, sep in result) == text`.
    """
    if max_chars < 2:
        raise ValueError("max_chars doit être au moins égal à 2.")
    if not text:
        return []
    pieces: list[tuple[str, str]] = []
    remaining = text
    while len(remaining) > max_chars:
        left, separator, right = _split_once(remaining, max_chars)
        if not left or len(left) > max_chars:
            raise ChunkIntegrityError("Découpage interne incohérent.")
        pieces.append((left, separator))
        if not right:
            remaining = ""
            break
        remaining = right
    if remaining:
        core = remaining.rstrip()
        trailing = remaining[len(core):]
        if not core:
            # Reste composé uniquement d'espaces : il devient le séparateur final
            # de la pièce précédente (invariance de concaténation préservée).
            if pieces:
                prev_text, prev_sep = pieces[-1]
                pieces[-1] = (prev_text, prev_sep + remaining)
            else:
                return []
        else:
            pieces.append((core, trailing))
    return pieces


def expected_separator_total(text: str) -> int:
    """Utilitaire de diagnostic : nombre de caractères d'espaces du texte."""
    return sum(len(m.group(0)) for m in _WS_RE.finditer(text))


class _ChunkBuilder:
    def __init__(self, max_chars: int) -> None:
        self.max_chars = max_chars
        self._chunks: list[Chunk] = []
        self._current: Chunk | None = None
        self._piece_counter = 0
        # Compteur monotone : `_chunks` peut être vidé au fil de l'eau par
        # `write_chunks_jsonl`, l'index d'un lot ne doit jamais reculer.
        self._chunk_counter = 0
        self.total_pieces = 0
        self.total_characters = 0

    def _finalize_current(self) -> None:
        if self._current is not None and self._current.pieces:
            self._current.index = self._chunk_counter
            self._chunk_counter += 1
            self._chunks.append(self._current)
        self._current = None

    def _context_key(self, segment: Segment) -> tuple[Any, Any]:
        return (segment.page, segment.chapter if segment.chapter is not None else segment.chapter_title)

    def add_segment(self, segment: Segment) -> None:
        if not segment.text or not segment.text.strip():
            return
        if segment.text != segment.text.strip():
            raise ChunkIntegrityError(
                f"Le segment {segment.id} doit être fourni sans espaces de bord."
            )
        self.total_segments = getattr(self, "total_segments", 0) + 1
        self.total_characters += len(segment.text)
        split_pieces = split_segment_text(segment.text, self.max_chars)
        for part_index, (piece_text, separator) in enumerate(split_pieces):
            if self._current is not None:
                same_context = (
                    self._current.page == segment.page
                    and self._current.chapter == segment.chapter
                    and self._current.chapter_title == segment.chapter_title
                )
                would_overflow = self._current.chars + len(piece_text) > self.max_chars
                if not same_context or would_overflow:
                    self._finalize_current()
            if self._current is None:
                self._current = Chunk(
                    index=-1,
                    pieces=[],
                    page=segment.page,
                    chapter=segment.chapter,
                    chapter_title=segment.chapter_title,
                    label=segment.label,
                )
            piece = Piece(
                id=f"p{self._piece_counter:08d}",
                segment_id=segment.id,
                text=piece_text,
                separator=separator,
                part_index=part_index,
                page=segment.page,
                chapter=segment.chapter,
                chapter_title=segment.chapter_title,
                label=segment.label,
            )
            self._piece_counter += 1
            self.total_pieces += 1
            self._current.pieces.append(piece)

    def finish(self) -> list[Chunk]:
        self._finalize_current()
        return self._chunks


def iterate_chunks(segments: Iterable[Segment], max_chars: int) -> Iterator[Chunk]:
    """Générateur de lots sans charger tout le document en mémoire."""
    builder = _ChunkBuilder(max_chars)
    for segment in segments:
        builder.add_segment(segment)
        while builder._chunks:
            yield builder._chunks.pop(0)
    builder.finish()
    while builder._chunks:
        yield builder._chunks.pop(0)


def build_chunks(segments: Sequence[Segment] | Iterable[Segment], max_chars: int) -> list[Chunk]:
    """Version pratique (tests, petits documents) : tous les lots en mémoire."""
    builder = _ChunkBuilder(max_chars)
    for segment in segments:
        builder.add_segment(segment)
    return builder.finish()


def write_chunks_jsonl(
    segments: Iterable[Segment],
    max_chars: int,
    chunks_path: Path,
    index_path: Path | None = None,
) -> ChunkIndex:
    """Écrit les lots en JSONL avec index d'offsets pour une lecture ultérieure."""
    chunks_path.parent.mkdir(parents=True, exist_ok=True)
    offsets: list[int] = []
    metas: list[ChunkMeta] = []
    total_pieces = 0
    total_segments = 0
    total_characters = 0
    tmp_path = chunks_path.with_suffix(chunks_path.suffix + ".tmp")
    with open(tmp_path, "wb") as handle:
        builder = _ChunkBuilder(max_chars)

        def flush_ready() -> None:
            while builder._chunks:
                chunk = builder._chunks.pop(0)
                line = json.dumps(chunk.to_dict(), ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
                offsets.append(handle.tell())
                handle.write(line)
                metas.append(
                    ChunkMeta(
                        index=chunk.index,
                        chars=chunk.chars,
                        piece_count=len(chunk.pieces),
                        page=chunk.page,
                        chapter=chunk.chapter,
                        chapter_title=chunk.chapter_title,
                        label=chunk.label,
                    )
                )

        for segment in segments:
            if not segment.text or not segment.text.strip():
                continue
            total_segments += 1
            total_characters += len(segment.text)
            before_pieces = builder.total_pieces
            builder.add_segment(segment)
            total_pieces += builder.total_pieces - before_pieces
            flush_ready()
        builder.finish()
        flush_ready()

    os.replace(tmp_path, chunks_path)
    index = ChunkIndex(
        total_chunks=len(metas),
        total_pieces=total_pieces,
        total_segments=total_segments,
        total_characters=total_characters,
        chunks=metas,
        offsets=offsets,
    )
    if index_path is not None:
        tmp_index = index_path.with_suffix(index_path.suffix + ".tmp")
        tmp_index.write_text(json.dumps(index.to_dict(), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_index, index_path)
    return index


def read_chunk(chunks_path: Path, offset: int) -> Chunk:
    with open(chunks_path, "rb") as handle:
        handle.seek(offset)
        line = handle.readline()
    return Chunk.from_dict(json.loads(line.decode("utf-8")))


def iter_chunks_jsonl(chunks_path: Path) -> Iterator[Chunk]:
    with open(chunks_path, "rb") as handle:
        for line in handle:
            if line.strip():
                yield Chunk.from_dict(json.loads(line.decode("utf-8")))


def reassemble_segments(
    chunks: Iterable[Chunk],
    translations: Mapping[str, str],
) -> dict[str, str]:
    """Réassemble les traductions de pièces en traductions de segments.

    Lève `ChunkIntegrityError` si une pièce est manquante ou vide : aucun bloc
    ne peut être silencieusement sauté.
    """
    order: dict[str, list[Piece]] = {}
    for chunk in chunks:
        for piece in chunk.pieces:
            order.setdefault(piece.segment_id, []).append(piece)

    result: dict[str, str] = {}
    for segment_id, pieces in order.items():
        pieces_sorted = sorted(pieces, key=lambda p: p.part_index)
        # Vérifie la continuité des indices de partie (0..n-1).
        if [p.part_index for p in pieces_sorted] != list(range(len(pieces_sorted))):
            raise ChunkIntegrityError(f"Parties manquantes pour le segment {segment_id}.")
        buffer: list[str] = []
        for piece in pieces_sorted:
            if piece.id not in translations:
                raise ChunkIntegrityError(f"Traduction absente pour la pièce {piece.id}.")
            translated = translations[piece.id]
            if not isinstance(translated, str) or not translated.strip():
                raise ChunkIntegrityError(f"Traduction vide pour la pièce {piece.id}.")
            buffer.append(translated.strip())
            buffer.append(piece.separator)
        result[segment_id] = "".join(buffer).strip()
    return result


def verify_coverage(segments: Sequence[Segment], chunks: Sequence[Chunk]) -> list[str]:
    """Retourne la liste des anomalies de couverture (vide si tout est intact)."""
    problems: list[str] = []
    expected = {seg.id: seg for seg in segments if seg.text and seg.text.strip()}
    pieces_by_segment: dict[str, list[Piece]] = {}
    seen_piece_ids: set[str] = set()
    for chunk in chunks:
        if chunk.chars > 0 and not chunk.pieces:
            problems.append(f"Lot {chunk.index} vide.")
        for piece in chunk.pieces:
            if piece.id in seen_piece_ids:
                problems.append(f"Pièce dupliquée : {piece.id}.")
            seen_piece_ids.add(piece.id)
            if not piece.text.strip():
                problems.append(f"Pièce vide : {piece.id}.")
            pieces_by_segment.setdefault(piece.segment_id, []).append(piece)
    for segment_id, segment in expected.items():
        pieces = sorted(pieces_by_segment.get(segment_id, []), key=lambda p: p.part_index)
        if not pieces:
            problems.append(f"Segment sauté : {segment_id}.")
            continue
        rebuilt = "".join(p.text + p.separator for p in pieces)
        if rebuilt != segment.text:
            problems.append(f"Texte altéré lors du découpage : {segment_id}.")
    unknown = set(pieces_by_segment) - set(expected)
    if unknown:
        problems.append(f"Segments inattendus : {sorted(unknown)[:5]}.")
    return problems
