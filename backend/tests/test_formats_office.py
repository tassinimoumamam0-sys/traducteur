from __future__ import annotations

import hashlib
import posixpath
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from app.formats.base import DocumentIntegrityError
from app.formats.registry import registry
from tests.factories import make_docx, make_epub, make_odt, make_png_bytes
from tests.helpers import run_engine


def _engine(filename: str):
    return registry.for_filename(filename)


def _zip_digests(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as zf:
        return {name: hashlib.sha256(zf.read(name)).hexdigest() for name in zf.namelist()}


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------


def test_docx_translates_body_tables_headers_and_keeps_styles_and_image(tmp_path: Path, settings):
    from docx import Document

    image_bytes = make_png_bytes((200, 60, 40))
    source = make_docx(tmp_path / "book.docx", image_bytes=image_bytes)
    engine = _engine("book.docx")
    marker = lambda s: "FR " + s  # noqa: E731

    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "book.fr.docx",
        settings,
        translate=marker,
    )

    texts = [s.text for s in segments]
    assert "The Old Book" in texts
    assert "Hello bright world, this is a faithful document." in texts
    assert "A simple line with many words to check the distribution." in texts
    assert "First cell text" in texts and "Second cell text" in texts
    assert "Header note" in texts and "Footer note" in texts
    assert any(s.label == "En-tête" for s in segments)
    assert any(s.label == "Pied de page" for s in segments)
    # Corps + en-tête + pied de page = 3 parties (chapitres de progression).
    assert result.total_chapters == 3
    assert {s.chapter for s in segments} == {1, 2, 3}
    assert result.images_total == 1

    # Reconstruction : le document se relit avec python-docx.
    doc = Document(str(output))
    paragraphs = doc.paragraphs
    assert paragraphs[0].text == "FR The Old Book"
    assert paragraphs[0].style.name.startswith("Heading")

    # Le paragraphe à runs multiples conserve ses styles (gras / italique) et
    # la concaténation des runs restitue exactement la traduction complète.
    runs = paragraphs[1].runs
    assert "".join(run.text for run in runs) == "FR Hello bright world, this is a faithful document."
    assert len(runs) == 3
    assert runs[1].bold is True
    assert runs[0].bold is not True
    runs2 = paragraphs[2].runs
    assert "".join(run.text for run in runs2) == "FR A simple line with many words to check the distribution."
    assert runs2[1].italic is True
    # Aucun run vidé de sa substance : la traduction est répartie au début des mots.
    assert runs[1].text.strip() and runs2[1].text.strip()

    table = doc.tables[0]
    assert table.cell(0, 0).text == "FR First cell text"
    assert table.cell(0, 1).text == "FR Second cell text"
    assert doc.sections[0].header.paragraphs[0].text == "FR Header note"
    assert doc.sections[0].footer.paragraphs[0].text == "FR Footer note"

    # Image et ressources non textuelles : identiques à l'octet près.
    src_digests = _zip_digests(source)
    out_digests = _zip_digests(output)
    assert set(src_digests) == set(out_digests)
    translated_parts = {"word/document.xml", "word/header1.xml", "word/footer1.xml"}
    for name, digest in src_digests.items():
        if name in translated_parts:
            assert out_digests[name] != digest
        else:
            assert out_digests[name] == digest, name
    with zipfile.ZipFile(output) as out_zip:
        media_name = next(n for n in out_zip.namelist() if n.startswith("word/media/"))
        assert out_zip.read(media_name) == image_bytes
        assert out_zip.testzip() is None

    integrity = rebuild.integrity
    assert integrity.verified is True
    assert integrity.images_total == 1 and integrity.images_unchanged == 1
    assert integrity.assets_total == integrity.assets_unchanged > 0


def test_docx_missing_translation_raises_integrity_error(tmp_path: Path, settings):
    from app.formats.base import ExtractContext, RebuildContext, SegmentSink

    source = make_docx(tmp_path / "book.docx")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    engine = _engine("book.docx")
    engine.extract(ExtractContext(source, work, "book.docx", settings, sink))
    sink.close()
    with pytest.raises(DocumentIntegrityError):
        engine.rebuild(RebuildContext(source, work, tmp_path / "out.docx", "book.docx", settings, {}))


def test_docx_invalid_zip_reports_clear_error(tmp_path: Path, settings):
    from app.formats.base import ExtractContext, SegmentSink

    source = tmp_path / "faux.docx"
    source.write_bytes(b"not a zip file")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    with pytest.raises(ValueError, match="ZIP valide"):
        _engine("faux.docx").extract(ExtractContext(source, work, "faux.docx", settings, sink))
    sink.close()


# ---------------------------------------------------------------------------
# ODT
# ---------------------------------------------------------------------------


def test_odt_translates_paragraphs_spans_tables_and_preserves_assets(tmp_path: Path, settings):
    from lxml import etree as lxml_etree

    image_bytes = make_png_bytes((20, 120, 170))
    source = make_odt(tmp_path / "doc.odt", image_bytes=image_bytes)
    engine = _engine("doc.odt")
    marker = lambda s: "FR " + s  # noqa: E731

    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "doc.fr.odt",
        settings,
        translate=marker,
    )

    texts = [s.text for s in segments]
    assert "The Old Book" in texts
    assert "Hello bright world, this is a faithful document." in texts
    assert "Paragraph with a link label and a note." in texts
    assert "First cell text" in texts and "Second cell text" in texts
    assert "Header note" in texts and "Footer note" in texts
    assert len(segments) == 7
    assert result.total_chapters == 2
    assert result.images_total == 2  # Pictures/logo.png + Thumbnails/thumbnail.png

    NS = {
        "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
        "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
        "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
        "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
        "xlink": "http://www.w3.org/1999/xlink",
    }
    with zipfile.ZipFile(output) as out_zip:
        first = out_zip.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
        assert out_zip.read("mimetype") == b"application/vnd.oasis.opendocument.text"
        assert out_zip.testzip() is None

        content = lxml_etree.fromstring(out_zip.read("content.xml"))
        body = content.find("office:body/office:text", NS)
        h = body.find("text:h", NS)
        assert h.text == "FR The Old Book"
        paragraphs = body.findall("text:p", NS)
        # Paragraphe 1 : texte + span stylé + queue de span.
        first_p = paragraphs[0]
        span = first_p.find("text:span", NS)
        assert span is not None
        assert span.get(f"{{{NS['text']}}}style-name") == "Strong_20_Emphasis"
        span_text = (first_p.text or "") + (span.text or "") + (span.tail or "")
        assert span_text == "FR Hello bright world, this is a faithful document."
        assert span.text and span.text.strip()  # le style reste porté par du texte réel
        # Paragraphe 2 : lien conservé avec sa destination intacte.
        second_p = paragraphs[1]
        link = second_p.find("text:a", NS)
        assert link is not None
        assert link.get(f"{{{NS['xlink']}}}href") == "https://example.com/page"
        full_second = (second_p.text or "") + "".join(
            (child.text or "") + (child.tail or "") for child in second_p
        )
        assert full_second == "FR Paragraph with a link label and a note."
        # Tableau.
        cells = body.findall("table:table/table:table-row/table:table-cell/text:p", NS)
        assert [c.text for c in cells] == ["FR First cell text", "FR Second cell text"]
        # Image : référence et nom de cadre inchangés.
        frame = body.find(".//draw:frame", NS)
        assert frame is not None and frame.get(f"{{{NS['draw']}}}name") == "Image1"
        image = frame.find("draw:image", NS)
        assert image is not None and image.get(f"{{{NS['xlink']}}}href") == "Pictures/logo.png"

        styles = lxml_etree.fromstring(out_zip.read("styles.xml"))
        header_p = styles.find(".//office:master-styles//style:header/text:p", {**NS, "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0"})
        footer_p = styles.find(".//office:master-styles//style:footer/text:p", {**NS, "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0"})
        assert header_p is not None and header_p.text == "FR Header note"
        assert footer_p is not None and footer_p.text == "FR Footer note"

    src_digests = _zip_digests(source)
    out_digests = _zip_digests(output)
    assert set(src_digests) == set(out_digests)
    for name, digest in src_digests.items():
        if name in {"content.xml", "styles.xml"}:
            assert out_digests[name] != digest
        else:
            assert out_digests[name] == digest, name
    with zipfile.ZipFile(output) as out_zip:
        assert out_zip.read("Pictures/logo.png") == image_bytes
        assert out_zip.read("META-INF/manifest.xml") == zipfile.ZipFile(source).read("META-INF/manifest.xml")

    integrity = rebuild.integrity
    assert integrity.verified is True
    assert integrity.images_total == 2 and integrity.images_unchanged == 2
    assert integrity.assets_total == integrity.assets_unchanged > 0


def test_odt_without_mimetype_is_normalized_with_warning(tmp_path: Path, settings):
    source = tmp_path / "sans-mimetype.odt"
    with zipfile.ZipFile(source, "w") as zf:
        zf.writestr("content.xml", '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text><text:p>Hello world</text:p></office:text></office:body></office:document-content>')
    engine = _engine("sans-mimetype.odt")
    result, _segments, rebuild, output = run_engine(
        engine, source, tmp_path / "work", tmp_path / "out.odt", settings, translate=lambda s: "FR " + s
    )
    assert any("mimetype" in w for w in result.warnings)
    with zipfile.ZipFile(output) as zf:
        first = zf.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
        assert zf.read("content.xml").decode("utf-8").find("FR Hello world") != -1
    assert rebuild.integrity.verified is True


# ---------------------------------------------------------------------------
# EPUB
# ---------------------------------------------------------------------------


def test_epub_translates_chapters_metadata_and_toc_while_assets_stay_intact(tmp_path: Path, settings):
    image_bytes = make_png_bytes((160, 30, 80), (60, 90))
    source = make_epub(tmp_path / "book.epub", image_bytes=image_bytes)
    engine = _engine("book.epub")
    marker = lambda s: "FR " + s  # noqa: E731

    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "book.fr.epub",
        settings,
        translate=marker,
    )

    assert result.total_chapters == 2
    assert result.images_total == 1
    labels = [s.label for s in segments]
    assert "First Chapter" in labels and "Second Chapter" in labels
    # Les libellés de chapitres proviennent du sommaire NCX.
    chapter_segments = [s for s in segments if s.chapter is not None]
    assert {s.chapter for s in chapter_segments} == {1, 2}
    assert {s.chapter_title for s in chapter_segments} == {"First Chapter", "Second Chapter"}
    # Aucun segment de code CSS, aucune balise, aucun chemin d'image.
    joined = "\n".join(s.text for s in segments)
    assert "font-family" not in joined and "images/cover.png" not in joined

    XHTML = "http://www.w3.org/1999/xhtml"
    OPF = "http://www.idpf.org/2007/opf"
    DC = "http://purl.org/dc/elements/1.1/"
    NCX = "http://www.daisy.org/z3986/2005/ncx/"

    with zipfile.ZipFile(output) as zf:
        infos = zf.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"
        assert zf.testzip() is None

        # Chapitre 1 : texte, emphase, image et attribut alt.
        ch1_raw = zf.read("OEBPS/text/chapter1.xhtml")
        ch1 = etree.fromstring(ch1_raw)
        assert b"<!DOCTYPE html>" in ch1_raw
        h1 = ch1.find(f".//{{{XHTML}}}h1")
        assert h1 is not None and h1.text == "FR First Chapter"
        p = ch1.find(f".//{{{XHTML}}}p")
        assert p is not None
        em = p.find(f"{{{XHTML}}}em")
        assert em is not None and em.text and em.text.strip()
        p_text = (p.text or "") + "".join(
            (child.text or "") + (child.tail or "") for child in p if not isinstance(child.tag, type(None)) and child.tag != f"{{{XHTML}}}img"
        )
        # Chaque nœud texte séparé par <em> est un segment traduit distinct.
        assert p_text == "FR Hello FR bright FR world. This is the first chapter of a faithful book."
        img = ch1.find(f".//{{{XHTML}}}img")
        assert img is not None
        assert img.get("src") == "../images/cover.png"
        assert img.get("alt") == "FR A red cover"
        html_el = ch1.getroot() if hasattr(ch1, "getroot") else ch1
        assert html_el.get("{http://www.w3.org/XML/1998/namespace}lang") == "en"

        # Chapitre 2 : ponctuation typographique préservée dans la traduction.
        ch2 = etree.fromstring(zf.read("OEBPS/text/chapter2.xhtml"))
        ch2_paragraphs = ch2.findall(f".//{{{XHTML}}}p")
        assert ch2_paragraphs[0].text == "FR “Second chapter — with typographic quotes,” she said."
        assert ch2_paragraphs[1].text == "FR The end of the story."

        # OPF : métadonnées DC traduites, creator / language / manifest intacts.
        opf = etree.fromstring(zf.read("OEBPS/content.opf"))
        metadata = opf.find(f"{{{OPF}}}metadata")
        assert metadata.find(f"{{{DC}}}title").text == "FR The Old Book"
        assert metadata.find(f"{{{DC}}}description").text == "FR A faithful story about brave people."
        assert metadata.find(f"{{{DC}}}subject").text == "FR Fiction"
        assert metadata.find(f"{{{DC}}}creator").text == "Jane Writer"
        assert metadata.find(f"{{{DC}}}language").text == "en"
        manifest = opf.find(f"{{{OPF}}}manifest")
        hrefs = [item.get("href") for item in manifest]
        assert hrefs == ["toc.ncx", "styles/main.css", "images/cover.png", "text/chapter1.xhtml", "text/chapter2.xhtml"]

        # NCX : titre du sommaire et libellés de navigation traduits, structure conservée.
        ncx = etree.fromstring(zf.read("OEBPS/toc.ncx"))
        assert ncx.find(f"{{{NCX}}}docTitle/{{{NCX}}}text").text == "FR The Old Book"
        nav_labels = [
            text_el.text
            for nav_label in ncx.iter(f"{{{NCX}}}navLabel")
            for text_el in nav_label.findall(f"{{{NCX}}}text")
        ]
        assert nav_labels == ["FR First Chapter", "FR Second Chapter"]
        content_srcs = [el.get("src") for el in ncx.iter(f"{{{NCX}}}content")]
        assert content_srcs == ["text/chapter1.xhtml", "text/chapter2.xhtml"]

        # Ressources strictement intactes.
        src_zip = zipfile.ZipFile(source)
        assert zf.read("OEBPS/images/cover.png") == image_bytes
        for name in ("META-INF/container.xml", "OEBPS/styles/main.css", "OEBPS/images/cover.png"):
            assert zf.read(name) == src_zip.read(name), name
        src_zip.close()

    src_digests = _zip_digests(source)
    out_digests = _zip_digests(output)
    assert set(src_digests) == set(out_digests)
    edited = {
        "OEBPS/content.opf",
        "OEBPS/toc.ncx",
        "OEBPS/text/chapter1.xhtml",
        "OEBPS/text/chapter2.xhtml",
    }
    for name, digest in src_digests.items():
        if name in edited:
            assert out_digests[name] != digest, name
        else:
            assert out_digests[name] == digest, name

    integrity = rebuild.integrity
    assert integrity.verified is True
    assert integrity.images_total == 1 and integrity.images_unchanged == 1
    assert integrity.assets_total == integrity.assets_unchanged > 0


def test_epub_invalid_archive_raises_value_error(tmp_path: Path, settings):
    from app.formats.base import ExtractContext, SegmentSink

    source = tmp_path / "bad.epub"
    with zipfile.ZipFile(source, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    with pytest.raises(ValueError, match="container.xml"):
        _engine("bad.epub").extract(ExtractContext(source, work, "bad.epub", settings, sink))
    sink.close()
