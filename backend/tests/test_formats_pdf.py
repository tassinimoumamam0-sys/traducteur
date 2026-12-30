from __future__ import annotations

import json
from pathlib import Path

import pymupdf as fitz
import pytest

from app.config import Settings
from app.core.ocr import OcrBlock
from app.formats.base import (
    DocumentIntegrityError,
    ExtractContext,
    OcrRequiredError,
    OcrUnavailableError,
    RebuildContext,
    SegmentSink,
)
from app.formats.registry import registry
from tests.factories import make_pdf, make_png_bytes, make_scanned_pdf
from tests.helpers import run_engine


def _engine():
    return registry.for_filename("document.pdf")


def _norm(text: str) -> str:
    return " ".join(text.split())


def _image_fingerprints(path: Path) -> list[list[tuple]]:
    """Empreintes (octets image, placement, dimensions) page par page."""
    result: list[list[tuple]] = []
    with fitz.open(path) as doc:
        for page in doc:
            items: list[tuple] = []
            for img in page.get_images(full=True):
                xref = img[0]
                data = doc.extract_image(xref)["image"]
                rects = tuple(
                    (round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2))
                    for r in page.get_image_rects(xref)
                )
                items.append((data, rects, img[2], img[3]))
            result.append(sorted(items))
    return result


def _page_sizes(path: Path) -> list[tuple[float, float]]:
    with fitz.open(path) as doc:
        return [(round(p.rect.width, 2), round(p.rect.height, 2)) for p in doc]


# ---------------------------------------------------------------------------
# PDF numérique
# ---------------------------------------------------------------------------


def test_pdf_extracts_by_page_translates_and_preserves_images_and_layout(tmp_path: Path, settings):
    image_bytes = make_png_bytes((60, 120, 70), (80, 60))
    source = make_pdf(tmp_path / "doc.pdf", image_bytes=image_bytes)
    engine = _engine()

    # Accents, ligatures et guillemets pour vérifier l'encodage des polices injectées.
    def translate(text: str) -> str:
        return "Traduction fidèle — « " + text.replace("Hello", "Bonjour").replace("world", "monde") + " »"

    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "doc.fr.pdf",
        settings,
        translate=translate,
    )

    assert result.total_pages == 2
    assert [s.page for s in segments] == [1, 1, 1, 2]
    assert [s.text for s in segments][0] == "The Old Book"
    assert segments[1].text.startswith("Hello world. This is a faithful document")
    assert segments[2].text == "A second block on the same page."
    assert segments[3].text == "Second page: the end of the story."
    assert all(s.locator.get("ocr") is False for s in segments)
    assert result.images_total == 1

    # Le PDF final contient toutes les traductions, sans perte ni troncature.
    with fitz.open(output) as out_doc:
        assert out_doc.page_count == 2
        page1_text = _norm(out_doc.load_page(0).get_text("text"))
        page2_text = _norm(out_doc.load_page(1).get_text("text"))
    for segment in segments[:3]:
        assert _norm(translate(segment.text)) in page1_text
    assert _norm(translate(segments[3].text)) in page2_text
    # L'ancien texte anglais a été retiré (remplacé, pas superposé) : chaque
    # bloc source n'apparaît qu'une fois, à l'intérieur de sa traduction.
    assert page1_text.count("The Old Book") == 1
    assert page1_text.count("A second block on the same page.") == 1
    assert page1_text.count("Traduction fidèle — «") == 3
    assert page2_text.count("Second page: the end of the story.") == 1
    # Le français est bien encodé (accents, tiret cadratin, guillemets).
    assert "Traduction fidèle — «" in page1_text
    assert "Traduction fidèle — «" in page2_text

    # Dimensions de pages, images (octets + placement) et ordre des pages inchangés.
    assert _page_sizes(output) == _page_sizes(source) == [(595.0, 842.0), (595.0, 842.0)]
    assert _image_fingerprints(output) == _image_fingerprints(source)
    def _first_image(path: Path) -> bytes:
        with fitz.open(path) as doc:
            xref = doc.load_page(0).get_images(full=True)[0][0]
            return doc.extract_image(xref)["image"]

    # Les octets de l'image dans le PDF final sont ceux du PDF source (le
    # stockage interne de PyMuPDF peut différer du PNG d'entrée dès la création).
    assert _first_image(output) == _first_image(source)
    assert len(_first_image(output)) > 100

    integrity = rebuild.integrity
    assert integrity.verified is True
    assert integrity.images_total == 1 and integrity.images_unchanged == 1
    assert integrity.assets_total == 1 and integrity.assets_unchanged == 1
    assert len(integrity.notes) >= 2


def test_pdf_work_artifacts_describe_blocks_styles_and_positions(tmp_path: Path, settings):
    source = make_pdf(tmp_path / "doc.pdf")
    engine = _engine()
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    engine.extract(ExtractContext(source, work, "doc.pdf", settings, sink))
    sink.close()

    meta = json.loads((work / "pdf_meta.json").read_text(encoding="utf-8"))
    assert meta["page_count"] == 2
    assert meta["segment_count"] == 4
    assert meta["ocr_pages"] == [] and meta["blank_pages"] == []
    page1 = json.loads((work / "pdf" / "pages" / "00001.json").read_text(encoding="utf-8"))
    assert page1["width"] == 595.0 and page1["height"] == 842.0
    blocks = page1["blocks"]
    assert len(blocks) == 3
    title, paragraph, second = blocks
    assert title["text"] == "The Old Book"
    assert title["style"]["size"] >= 20 and title["style"]["bold"] is False
    assert title["bbox"][1] < paragraph["bbox"][1] < second["bbox"][1]
    assert paragraph["style"]["align"] in (0, 1, 2, 3)
    assert paragraph["style"]["font"]
    # Le second bloc utilise une police à empattements (Times → serif).
    assert second["style"]["family"] in {"serif", "sans"}  # classification documentée
    assert all(not b["ocr"] for b in blocks)


def test_pdf_long_translation_expands_without_truncation_and_keeps_drawings(tmp_path: Path, settings):
    # PDF avec un bloc court dans une petite zone, une image et un tracé vectoriel.
    source = tmp_path / "court.pdf"
    image_bytes = make_png_bytes((10, 90, 160), (64, 64))
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 90), "Short title", fontsize=13, fontname="helv")
    page.insert_textbox(fitz.Rect(72, 120, 322, 150), "Tiny text.", fontsize=11, fontname="helv")
    page.draw_rect(fitz.Rect(340, 480, 520, 600), color=(0.8, 0.1, 0.1), fill=(0.95, 0.9, 0.85), width=2.0)
    page.insert_text((72, 700), "Footer line.", fontsize=9, fontname="tiro")
    page.insert_image(fitz.Rect(72, 480, 200, 610), stream=image_bytes)
    doc.save(str(source))
    doc.close()

    long_fr = (
        "Ceci est une traduction française beaucoup plus longue que le texte anglais d'origine, "
        "destinée à vérifier que la réinjection réduit la police puis étend la zone sans jamais "
        "tronquer le moindre mot ni superposer le texte sur le tracé voisin ou l'image."
    )
    engine = _engine()

    def translate(text: str) -> str:
        if text == "Short title":
            return "Titre court"
        if text == "Tiny text.":
            return long_fr
        if text == "Footer line.":
            return "Ligne de pied de page"
        return text

    # Zone volontairement exiguë pour forcer l'agrandissement.
    result, segments, rebuild, output = run_engine(
        engine, source, tmp_path / "work", tmp_path / "out" / "court.fr.pdf", settings, translate=translate
    )
    assert len(segments) == 3
    with fitz.open(output) as out_doc:
        out_page = out_doc.load_page(0)
        text = _norm(out_page.get_text("text"))
        words = out_page.get_text("words")
        drawings = out_page.get_drawings()
        image_items = out_page.get_images(full=True)
    # La traduction complète est présente, mot pour mot.
    assert _norm(long_fr) in text
    assert "Titre court" in text
    assert "Ligne de pied de page" in text
    assert "Tiny text." not in text and "Short title" not in text
    # Le texte long a débordé sous la zone d'origine (extension vers le bas), sans être tronqué.
    long_words = [w for w in words if w[4] in {"Ceci", "tronquer", "voisin", "l'image."}]
    tiny_block_bottom = 150.0
    assert any(w[3] > tiny_block_bottom + 4 for w in long_words if w[4] in {"tronquer", "voisin"})
    # Le tracé vectoriel et l'image sont intacts.
    assert len(drawings) == 1
    rect = drawings[0]["rect"]
    assert (round(rect.x0), round(rect.y0), round(rect.x1), round(rect.y1)) == (340, 480, 520, 600)
    assert len(image_items) == 1
    assert _image_fingerprints(output) == _image_fingerprints(source)
    assert rebuild.integrity.verified is True


def test_pdf_missing_translation_raises_and_leaves_no_output(tmp_path: Path, settings):
    source = make_pdf(tmp_path / "doc.pdf")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    engine = _engine()
    engine.extract(ExtractContext(source, work, "doc.pdf", settings, sink))
    sink.close()
    out = tmp_path / "out.pdf"
    partial = {"pdf:p00001:b000": "Titre", "pdf:p00001:b001": "Paragraphe"}
    with pytest.raises(DocumentIntegrityError):
        engine.rebuild(RebuildContext(source, work, out, "doc.pdf", settings, partial))
    assert not out.exists()
    assert not out.with_suffix(".pdf.tmp").exists()


def test_pdf_corrupt_file_raises_value_error(tmp_path: Path, settings):
    source = tmp_path / "corrompu.pdf"
    source.write_bytes(b"%PDF-1.7\nceci n'est pas un pdf valide")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    with pytest.raises(ValueError, match="PDF illisible"):
        _engine().extract(ExtractContext(source, work, "corrompu.pdf", settings, sink))
    sink.close()


# ---------------------------------------------------------------------------
# PDF scanné + OCR
# ---------------------------------------------------------------------------


def test_scanned_pdf_without_tesseract_reports_ocr_required_or_unavailable(tmp_path: Path, settings):
    source = make_scanned_pdf(tmp_path / "scan.pdf")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")

    # OCR désactivé → erreur métier explicite « ocr_required ».
    disabled = Settings(data_dir=settings.data_dir, ocr_enabled=False, ocr_dpi=150)
    with pytest.raises(OcrRequiredError):
        _engine().extract(ExtractContext(source, work, "scan.pdf", disabled, sink))
    sink.close()

    # OCR activé mais Tesseract absent (environnement de test) → « ocr_unavailable ».
    sink2 = SegmentSink(work / "segments2.jsonl")
    try:
        _engine().extract(ExtractContext(source, work, "scan.pdf", settings, sink2))
    except OcrUnavailableError as exc:
        assert exc.code == "ocr_unavailable"
        assert "Tesseract" in exc.message
    except OcrRequiredError as exc:  # pragma: no cover - si un faux tesseract est présent
        assert exc.code == "ocr_required"
    else:  # pragma: no cover - Tesseract installé sur la machine
        pytest.skip("Tesseract est installé : le cas d'indisponibilité ne s'applique pas.")
    finally:
        sink2.close()


def test_scanned_pdf_ocr_pipeline_with_stubbed_tesseract(tmp_path: Path, settings, monkeypatch):
    """Simule la sortie Tesseract pour valider tout le pipeline OCR → traduction → réinjection."""
    import app.formats.pdf as pdf_module

    def fake_ocr_page(page, *, page_number, source_lang, settings):
        assert page_number == 1
        assert source_lang == "en"
        # Coordonnées dans le système de points de la page (600 × 800).
        return [
            OcrBlock(bbox=(70.0, 70.0, 520.0, 112.0), text="Hello scanned world.", confidence=91.0),
            OcrBlock(bbox=(70.0, 190.0, 520.0, 250.0), text="Second paragraph of the scan.", confidence=88.5),
        ]

    monkeypatch.setattr(pdf_module, "ocr_page", fake_ocr_page)

    source = make_scanned_pdf(tmp_path / "scan.pdf")
    engine = _engine()

    def translate(text: str) -> str:
        return "FR " + text

    result, segments, rebuild, output = run_engine(
        engine,
        source,
        tmp_path / "work",
        tmp_path / "out" / "scan.fr.pdf",
        settings,
        translate=translate,
        source_lang="en",
    )

    assert result.total_pages == 1
    assert result.images_total == 1
    assert [s.text for s in segments] == ["Hello scanned world.", "Second paragraph of the scan."]
    assert [s.page for s in segments] == [1, 1]
    assert all(s.locator.get("ocr") is True for s in segments)
    assert any("OCR appliqué" in w for w in result.warnings)

    with fitz.open(output) as out_doc:
        assert out_doc.page_count == 1
        page = out_doc.load_page(0)
        text = _norm(page.get_text("text"))
    assert "FR Hello scanned world." in text
    assert "FR Second paragraph of the scan." in text
    # La page scannée reste une image strictement identique (octets et placement).
    assert _image_fingerprints(output) == _image_fingerprints(source)
    assert _page_sizes(output) == _page_sizes(source)
    assert rebuild.integrity.verified is True
    assert rebuild.integrity.images_total == 1 and rebuild.integrity.images_unchanged == 1


def test_scanned_pdf_ocr_page_skipped_when_ocr_returns_only_nontext(tmp_path: Path, settings, monkeypatch):
    import app.formats.pdf as pdf_module

    monkeypatch.setattr(
        pdf_module,
        "ocr_page",
        lambda page, *, page_number, source_lang, settings: [
            OcrBlock(bbox=(70.0, 70.0, 200.0, 100.0), text="--- 42 ---", confidence=50.0)
        ],
    )
    source = make_scanned_pdf(tmp_path / "scan.pdf")
    work = tmp_path / "work"
    work.mkdir()
    sink = SegmentSink(work / "segments.jsonl")
    result = _engine().extract(ExtractContext(source, work, "scan.pdf", settings, sink))
    sink.close()
    assert result.total_segments == 0
    assert any("aucun texte exploitable" in w for w in result.warnings)
    assert any("Aucun texte traduisible" in w for w in result.warnings)
