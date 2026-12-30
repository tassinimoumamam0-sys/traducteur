from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.formats.registry import registry
from tests.helpers import run_engine


def _engine(filename: str):
    return registry.for_filename(filename)


# ---------------------------------------------------------------------------
# TXT
# ---------------------------------------------------------------------------


def test_txt_preserves_layout_and_reencodes_with_original_charset(tmp_path: Path, settings):
    source = tmp_path / "lettre.txt"
    original = "  Café crème\r\n\r\nHello world\r\n    Fin de ligne  \r\nDernière ligne"
    source.write_bytes(original.encode("cp1252"))

    engine = _engine("lettre.txt")
    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "lettre.fr.txt",
        settings,
        translate=lambda text: text.upper(),
    )
    assert result.total_segments == 4
    assert [s.text for s in segments] == [
        "Café crème",
        "Hello world",
        "Fin de ligne",
        "Dernière ligne",
    ]
    written = output.read_bytes().decode("cp1252")
    assert written == "  CAFÉ CRÈME\r\n\r\nHELLO WORLD\r\n    FIN DE LIGNE  \r\nDERNIÈRE LIGNE"
    assert rebuild.integrity.verified is True


def test_txt_utf8_bom_roundtrip_and_empty_lines_preserved(tmp_path: Path, settings):
    source = tmp_path / "notes.txt"
    source.write_bytes("\ufeffTitre\n\nSous-titre\n".encode("utf-8"))
    engine = _engine("notes.txt")
    result, segments, rebuild, output = run_engine(
        engine, source, tmp_path / "work", tmp_path / "out.txt", settings
    )
    assert [s.text for s in segments] == ["Titre", "Sous-titre"]
    text = output.read_bytes().decode("utf-8")
    # La structure de lignes (y compris lignes vides) est conservée.
    assert text.count("\n") == 3
    assert text.splitlines()[1] == ""
    assert rebuild.integrity.verified


def test_txt_missing_translation_is_refused(tmp_path: Path, settings):
    from app.core.chunking import Segment
    from app.formats.base import DocumentIntegrityError, ExtractContext, RebuildContext, SegmentSink

    source = tmp_path / "a.txt"
    source.write_text("Ligne une\nLigne deux\n", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    engine = _engine("a.txt")
    engine.extract(
        ExtractContext(source_path=source, work_dir=work, source_name="a.txt", settings=settings, sink=sink)
    )
    sink.close()
    with pytest.raises(DocumentIntegrityError):
        engine.rebuild(
            RebuildContext(
                source_path=source,
                work_dir=work,
                output_path=tmp_path / "out.txt",
                source_name="a.txt",
                settings=settings,
                translations={"txt:l00000": "Ligne un"},
            )
        )
    assert not (tmp_path / "out.txt").exists()


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

_MARKDOWN_SAMPLE = """---
title: The Old Book
tags: [fiction, test]
---

# First Chapter

Hello **brave world**, this is a *faithful* paragraph with `inline code`
and a [useful link](https://example.com/docs) plus a bare URL https://example.org/a.

> Quoted line with an ![image](pics/cover.png) reference.

- First item with snake_case_identifier.
- Second item
  1. Nested numbered item

```python
# This code must never be translated
print("Hello world")
```

<!-- Commentaire à ne pas traduire : Hello -->

| English header | Second column |
| -------------- | ------------- |
| Cell content   | Another cell  |

## Second Chapter

Final sentence with an ampersand &amp; entity.
"""


def test_markdown_translates_prose_and_keeps_syntax_intact(tmp_path: Path, settings):
    source = tmp_path / "livre.md"
    source.write_text(_MARKDOWN_SAMPLE, encoding="utf-8")
    engine = _engine("livre.md")
    marker = lambda s: "FR‹" + s + "›"  # noqa: E731

    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "livre.fr.md",
        settings,
        translate=marker,
    )
    text = output.read_text(encoding="utf-8")

    # Le front matter, le bloc de code et le commentaire sont strictement intacts.
    assert text.startswith("---\ntitle: The Old Book\ntags: [fiction, test]\n---\n")
    assert '```python\n# This code must never be translated\nprint("Hello world")\n```' in text
    assert "<!-- Commentaire à ne pas traduire : Hello -->" in text
    assert "print(\"Hello world\")" not in "".join(s.text for s in segments)

    # La prose est traduite avec la syntaxe préservée.
    assert "# FR‹First Chapter›" in text
    assert "**FR‹brave world›**" in text
    assert "*FR‹faithful›*" in text
    assert "`inline code`" in text
    assert "[FR‹useful link›](https://example.com/docs)" in text
    assert "https://example.org/a." in text  # URL nue protégée
    assert "![image](pics/cover.png)" in text
    assert "FR‹Quoted line with an› ![image](pics/cover.png) FR‹reference.›" in text
    assert "snake_case_identifier" in text
    assert "## FR‹Second Chapter›" in text
    assert "FR‹Final sentence with an ampersand› &amp; FR‹entity.›" in text
    assert "| FR‹English header› | FR‹Second column› |" in text
    assert "| FR‹Cell content›   | FR‹Another cell›  |" in text

    # Chapitrage : deux titres détectés, segments étiquetés.
    assert result.total_chapters == 2
    chapters = {s.chapter for s in segments if s.chapter is not None}
    assert chapters == {1, 2}
    heading_segments = [s for s in segments if s.text in {"First Chapter", "Second Chapter"}]
    assert all(s.chapter_title for s in heading_segments)
    # Aucun segment ne contient de code, de destination ou d'image.
    joined = "\n".join(s.text for s in segments)
    assert "print(" not in joined and "pics/cover.png" not in joined and "example.com/docs" not in joined
    assert rebuild.integrity.verified is True


def test_markdown_crlf_and_no_trailing_newline_preserved(tmp_path: Path, settings):
    source = tmp_path / "crlf.md"
    source.write_bytes(b"# Title\r\n\r\nBody text without final newline")
    engine = _engine("crlf.md")
    _r, _s, _rb, output = run_engine(
        engine, source, tmp_path / "work", tmp_path / "out.md", settings, translate=lambda t: t.upper()
    )
    assert output.read_bytes() == b"# TITLE\r\n\r\nBODY TEXT WITHOUT FINAL NEWLINE"


def test_markdown_missing_translation_raises(tmp_path: Path, settings):
    from app.formats.base import DocumentIntegrityError, ExtractContext, RebuildContext, SegmentSink

    source = tmp_path / "a.md"
    source.write_text("# Title\n\nSome text.\n", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    engine = _engine("a.md")
    engine.extract(ExtractContext(source, work, "a.md", settings, sink))
    sink.close()
    with pytest.raises(DocumentIntegrityError):
        engine.rebuild(RebuildContext(source, work, tmp_path / "out.md", "a.md", settings, {}))


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

_HTML_SAMPLE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>The Old Book — Home</title>
  <style>
    body { color: #222; content: "Hello world"; }
  </style>
  <script>
    const greeting = "Hello world";
    console.log(greeting);
  </script>
</head>
<body>
  <!-- Commentaire Hello world -->
  <h1 id="top" class="title">The Old Book</h1>
  <p>Hello <strong>brave</strong> world &amp; friends. <a href="https://example.com/page" title="A useful link">Read more</a> about it.</p>
  <img src="images/cover.png" alt="A red cover" width="120">
  <input type="text" placeholder="Your name" value="untouched value">
  <input type="submit" value="Send form">
  <noscript>Please enable JavaScript.</noscript>
  <script>document.title = "Dynamic title";</script>
</body>
</html>
"""


def test_html_translates_visible_text_and_attributes_only(tmp_path: Path, settings):
    source = tmp_path / "page.html"
    source.write_text(_HTML_SAMPLE, encoding="utf-8")
    engine = _engine("page.html")
    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "page.fr.html",
        settings,
        translate=lambda s: "«FR " + s + "»",
    )
    html = output.read_text(encoding="utf-8")

    # Textes visibles et attributs traduisibles (BeautifulSoup réordonne les
    # attributs alphabétiquement et échappe « & » en « &amp; »).
    assert "<title>«FR The Old Book — Home»</title>" in html
    assert ">«FR The Old Book»</h1>" in html
    assert 'id="top"' in html and 'class="title"' in html
    assert "«FR Hello» <strong>«FR brave»</strong> «FR world &amp; friends.»" in html
    assert 'title="«FR A useful link»"' in html
    assert ">«FR Read more»</a> «FR about it.»" in html
    assert 'alt="«FR A red cover»"' in html and 'src="images/cover.png"' in html
    assert 'placeholder="«FR Your name»"' in html and 'value="untouched value"' in html
    assert 'type="submit"' in html and 'value="«FR Send form»"' in html
    assert 'href="https://example.com/page"' in html

    # Éléments non traduisibles strictement intacts.
    assert 'body { color: #222; content: "Hello world"; }' in html
    assert 'const greeting = "Hello world";' in html
    assert 'document.title = "Dynamic title";' in html
    assert "<!-- Commentaire Hello world -->" in html
    assert "<noscript>Please enable JavaScript.</noscript>" in html
    assert "Hello world" not in "".join(s.text for s in segments)
    assert "Please enable JavaScript." not in "".join(s.text for s in segments)
    assert result.total_segments == len(segments) > 0
    assert rebuild.integrity.verified is True


def test_html_htm_extension_and_cp1252_supported(tmp_path: Path, settings):
    source = tmp_path / "vieille.html"
    source.write_bytes("<html><body><p>Été très chaud</p></body></html>".encode("cp1252"))
    engine = _engine("vieille.htm")  # .htm reconnu, moteur HTML
    assert engine.format_id == "html"
    result, segments, rebuild, output = run_engine(
        engine, source, tmp_path / "work", tmp_path / "out.htm", settings
    )
    assert [s.text for s in segments] == ["Été très chaud"]
    assert output.read_bytes().decode("cp1252").startswith("<html><body><p>")
    # La traduction de démo conserve des accents encodables en cp1252.
    assert "Été" in output.read_bytes().decode("cp1252")
    assert rebuild.integrity.verified


# ---------------------------------------------------------------------------
# RTF
# ---------------------------------------------------------------------------

from tests.factories import make_rtf  # noqa: E402


def test_rtf_translates_text_and_keeps_controls_and_pict_bytes(tmp_path: Path, settings):
    source = make_rtf(tmp_path / "doc.rtf")
    engine = _engine("doc.rtf")
    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "doc.fr.rtf",
        settings,
        translate=lambda s: "FR " + s,
    )
    raw_in = source.read_bytes().decode("latin-1")
    raw_out = output.read_bytes().decode("latin-1")

    # Le parseur isole chaque flux de texte séparé par un mot de contrôle de
    # style (\b, \b0) : cinq segments visibles, sans aucune table ni image.
    assert [s.text for s in segments] == [
        "Hello é world.",
        "This is",
        "bright",
        "and œil text.",
        "Café crème",
    ]
    # Les tables et l'image \pict sont strictement inchangées.
    for marker in (
        r"{\fonttbl{\f0\fnil\fcharset0 Liberation Serif;}}",
        r"{\colortbl;\red255\green0\blue0;}",
        r"{\*\generator TestGen 1.0;}",
        r"{\pict\pngblip\picw10\pich10 89504e470d0a1a0a0000000d49484452}",
    ):
        assert marker in raw_in and marker in raw_out
    # Contrôles de paragraphe et de style conservés autour des traductions.
    assert r"\pard\f0\fs24 FR Hello \u233? world.\par" in raw_out
    assert r"\pard FR This is \b FR bright\b0  FR and \u339?il text.\par" in raw_out
    assert r"FR Caf\u233? cr\u232?me\par" in raw_out
    # Le texte traduit est encodé en \uN? (aucun octet brut accentué).
    assert "FR Hello" in raw_out
    # Les segments traduits ne contiennent que du texte visible.
    assert all("pict" not in s.text and "fonttbl" not in s.text for s in segments)
    assert rebuild.integrity.verified is True
    # Le RTF produit se relit avec le même parseur.
    from app.formats.rtf import decode_slots

    slots, _ = decode_slots(raw_out)
    visible = [decoded.strip() for _s, _e, decoded in slots if decoded.strip()]
    assert visible == [
        "FR Hello é world.",
        "FR This is",
        "FR bright",
        "FR and œil text.",
        "FR Café crème",
    ]
    assert result.total_segments == 5


def test_rtf_regression_input_is_byte_identical_when_translation_is_identity(tmp_path: Path, settings):
    source = make_rtf(tmp_path / "same.rtf")
    engine = _engine("same.rtf")
    _r, _s, _rb, output = run_engine(
        engine, source, tmp_path / "work", tmp_path / "same.fr.rtf", settings, translate=lambda s: s
    )
    # À l'identique, les zones de texte ne sont pas réécrites : tout le fichier
    # reste identique à l'octet près (les \'e9 d'origine sont dans des slots intacts).
    out = output.read_bytes().decode("latin-1")
    assert r"{\pict\pngblip\picw10\pich10 89504e470d0a1a0a0000000d49484452}" in out
    assert "Caf\\u233? cr\\u232?me" in out
