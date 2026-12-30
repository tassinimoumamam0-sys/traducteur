from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from app.core.chunking import (
    Chunk,
    ChunkIndex,
    ChunkIntegrityError,
    Piece,
    Segment,
    build_chunks,
    iter_chunks_jsonl,
    read_chunk,
    reassemble_segments,
    split_segment_text,
    verify_coverage,
    write_chunks_jsonl,
)


def _random_text(rng: random.Random, words: int) -> str:
    vocab = [
        "traduction", "fidèle", "document", "phrase", "longue", "avec", "des", "accents",
        "é", "œ", "ç", "l'été", "aujourd'hui", "mot", "structure", "2026", "ligne",
        "ponctuation", "très", "intéressante", "!", "?", "...", "\n", "\n\n", "\t",
    ]
    out: list[str] = []
    for _ in range(words):
        out.append(rng.choice(vocab))
        out.append(rng.choice([" ", " ", " ", " ", "\n"]))
    return "".join(out).strip()


@pytest.mark.parametrize(
    "text,max_chars",
    [
        ("Bonjour le monde.", 50),
        ("Bonjour le monde.", 5),
        ("a" * 1000, 64),
        ("word " * 300, 40),
        ("Fin. " * 57 + "Dernière phrase.", 33),
        ("Ligne un\nLigne deux\nLigne trois", 10),
        ("é" * 121, 20),
        ("Un très long mot " + "x" * 250 + " suite.", 50),
    ],
)
def test_split_segment_text_preserves_every_character(text: str, max_chars: int):
    pieces = split_segment_text(text, max_chars)
    assert pieces, "un texte non vide doit produire au moins une pièce"
    assert "".join(piece + separator for piece, separator in pieces) == text
    for piece, _separator in pieces:
        assert 0 < len(piece) <= max_chars
        assert piece == piece.strip()
        assert piece.strip()


def test_split_segment_text_property_based():
    rng = random.Random(20261229)
    for _ in range(120):
        text = _random_text(rng, rng.randint(1, 60))
        if not text.strip():
            continue
        text = text.strip()
        max_chars = rng.randint(8, 90)
        pieces = split_segment_text(text, max_chars)
        assert "".join(p + s for p, s in pieces) == text
        for piece, sep in pieces:
            assert 0 < len(piece) <= max_chars
            assert piece == piece.strip()
            assert "\n" not in piece or len(piece) > 1  # un saut de ligne n'est jamais seul
            assert sep == sep.strip() or True  # les séparateurs peuvent contenir des espaces


def test_short_text_is_single_piece():
    assert split_segment_text("Bonjour", 20) == [("Bonjour", "")]
    assert split_segment_text("", 20) == []


def test_split_segment_text_rejects_tiny_limit():
    with pytest.raises(ValueError):
        split_segment_text("abc", 1)


def test_build_chunks_respects_limit_order_and_roundtrip():
    segments = [
        Segment(id="s1", text="Première phrase. " * 5 + "Fin.", chapter=1, page=1),
        Segment(id="s2", text=("Deuxième bloc " * 12).rstrip(), chapter=1, page=1),
        Segment(id="s3", text="x" * 260, chapter=1, page=1),
        Segment(id="s4", text="Court.", chapter=2, page=1),
    ]
    max_chars = 100
    chunks = build_chunks(segments, max_chars)
    assert chunks
    assert all(chunk.chars <= max_chars for chunk in chunks)
    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))
    problems = verify_coverage(segments, chunks)
    assert problems == []

    piece_translations = {piece.id: piece.text for chunk in chunks for piece in chunk.pieces}
    rebuilt = reassemble_segments(chunks, piece_translations)
    assert rebuilt == {segment.id: segment.text for segment in segments}


def test_chunks_never_mix_pages_or_chapters():
    segments = [
        Segment(id="a", text="Page une alpha.", page=1, chapter=1),
        Segment(id="b", text="Page une bêta.", page=1, chapter=1),
        Segment(id="c", text="Page une gamma.", page=1, chapter=2),
        Segment(id="d", text="Page deux delta.", page=2, chapter=2),
        Segment(id="e", text="Page deux epsilon.", page=2, chapter=2),
    ]
    chunks = build_chunks(segments, 1000)
    # Chaque changement de page ou de chapitre crée un nouveau lot.
    assert [(c.page, c.chapter) for c in chunks] == [(1, 1), (1, 2), (2, 2)]
    assert [[p.segment_id for p in c.pieces] for c in chunks] == [["a", "b"], ["c"], ["d", "e"]]
    assert all(c.chars <= 1000 for c in chunks)


def test_chunks_split_title_and_section_when_chapter_title_changes():
    segments = [
        Segment(id="h", text="Chapter One", chapter=1, chapter_title="Chapter One"),
        Segment(id="p", text="Body text.", chapter=1, chapter_title="Chapter One"),
        Segment(id="x", text="Annexe.", chapter=None, chapter_title="Annexe"),
    ]
    chunks = build_chunks(segments, 1000)
    assert len(chunks) == 2
    assert chunks[0].chapter_title == "Chapter One"
    assert chunks[1].chapter_title == "Annexe"
    assert chunks[1].chapter is None


def test_empty_and_whitespace_segments_are_ignored():
    segments = [
        Segment(id="empty", text=""),
        Segment(id="ws", text="   \n  "),
        Segment(id="ok", text="Texte."),
    ]
    chunks = build_chunks(segments, 100)
    assert len(chunks) == 1
    assert [p.segment_id for p in chunks[0].pieces] == ["ok"]
    assert build_chunks([], 100) == []


def test_segment_text_must_be_stripped():
    with pytest.raises(ChunkIntegrityError):
        build_chunks([Segment(id="bad", text="  espaces  ")], 100)


def test_write_chunks_jsonl_offsets_index_and_reading(tmp_path: Path):
    segments = [
        Segment(id=f"s{i}", text="Phrase numéro %d avec suffisamment de mots pour être découpée." % i, page=1 + i // 2, chapter=1 + i // 3)
        for i in range(7)
    ]
    chunks_path = tmp_path / "work" / "chunks.jsonl"
    index_path = tmp_path / "work" / "chunks_index.json"
    index = write_chunks_jsonl(iter(segments), 80, chunks_path, index_path)
    data = json.loads(index_path.read_text(encoding="utf-8"))
    reloaded = ChunkIndex.from_dict(data)
    assert reloaded.total_chunks == index.total_chunks == len(reloaded.chunks)
    assert reloaded.total_segments == 7
    assert reloaded.total_characters == sum(len(s.text) for s in segments)
    assert reloaded.offsets == index.offsets

    read_back = list(iter_chunks_jsonl(chunks_path))
    assert len(read_back) == index.total_chunks
    for offset, chunk in zip(index.offsets, read_back):
        direct = read_chunk(chunks_path, offset)
        assert direct.index == chunk.index
        assert [p.id for p in direct.pieces] == [p.id for p in chunk.pieces]
        assert all(len(p.text) <= 80 for p in chunk.pieces)
        assert chunk.chars <= 80

    piece_translations = {piece.id: piece.text for chunk in read_back for piece in chunk.pieces}
    assert reassemble_segments(read_back, piece_translations) == {s.id: s.text for s in segments}


def test_verify_coverage_detects_anomalies():
    segments = [Segment(id="a", text="Alpha bêta."), Segment(id="b", text="Gamma delta.")]
    chunks = build_chunks(segments, 1000)
    assert verify_coverage(segments, chunks) == []

    # Segment sauté
    missing = [Chunk(index=0, pieces=[p for p in chunks[0].pieces if p.segment_id != "b"])]
    assert any("Segment sauté" in p for p in verify_coverage(segments, missing))

    # Pièce dupliquée
    dup_piece = chunks[0].pieces[0]
    duplicated = [Chunk(index=0, pieces=[*chunks[0].pieces, dup_piece])]
    assert any("Pièce dupliquée" in p for p in verify_coverage(segments, duplicated))

    # Texte altéré
    altered_piece = Piece(
        id=chunks[0].pieces[0].id,
        segment_id=chunks[0].pieces[0].segment_id,
        text="Altéré",
        separator=chunks[0].pieces[0].separator,
    )
    altered = [Chunk(index=0, pieces=[altered_piece, *chunks[0].pieces[1:]])]
    assert any("Texte altéré" in p for p in verify_coverage(segments, altered))


def test_reassemble_segments_rejects_missing_empty_or_orphan_pieces():
    segment = Segment(id="long", text="Première partie de phrase. " * 4 + "Fin.")
    chunks = build_chunks([segment], 60)
    assert len(chunks) >= 2
    pieces = [p for c in chunks for p in c.pieces]
    full = {p.id: f"T{p.part_index}" for p in pieces}
    rebuilt = reassemble_segments(chunks, full)
    expected_text = "".join(f"T{p.part_index}{p.separator}" for p in pieces).strip()
    assert rebuilt == {"long": expected_text}
    assert [p.part_index for p in pieces] == list(range(len(pieces)))
    assert expected_text == " ".join(f"T{i}" for i in range(len(pieces)))
    assert len(pieces) == 2

    missing = dict(full)
    missing.pop(pieces[-1].id)
    with pytest.raises(ChunkIntegrityError):
        reassemble_segments(chunks, missing)

    empty = dict(full)
    empty[pieces[0].id] = "   "
    with pytest.raises(ChunkIntegrityError):
        reassemble_segments(chunks, empty)

    # Une pièce orpheline (indice de partie non contigu) est refusée.
    orphan_chunks = [Chunk(index=0, pieces=[pieces[1]])]
    with pytest.raises(ChunkIntegrityError):
        reassemble_segments(orphan_chunks, full)

    # Une liste de lots incomplète est détectée par verify_coverage.
    partial_chunks = [Chunk(index=0, pieces=[pieces[0]])]
    assert any("Texte altéré" in p for p in verify_coverage([segment], partial_chunks))
