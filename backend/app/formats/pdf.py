"""Moteur PDF : extraction structurée par page, OCR des scans, réinjection.

Pipeline :
1. extraction des blocs texte avec coordonnées, police, taille, couleur et
   alignement dominants ;
2. si une page ne contient pas de texte exploitable mais possède des images ou
   des tracés (page scannée), OCR Tesseract préalable ;
3. réinjection du français dans les zones d'origine : suppression du texte
   d'origine par rédaction (images et tracés intacts), puis insert_textbox avec
   ajustement automatique de la taille et de la hauteur si nécessaire.

Les images ne sont jamais régénérées : leurs octets, dimensions et placements
sont contrôlés par empreinte SHA-256 avant et après reconstruction.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:  # PyMuPDF >= 1.24 expose le module `pymupdf`
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz  # type: ignore

from app.config import Settings
from app.core.ocr import OcrBlock, ocr_page
from app.formats.base import (
    DocumentIntegrityError,
    ExtractContext,
    ExtractResult,
    FormatEngine,
    RebuildContext,
    RebuildError,
    RebuildResult,
)
from app.models import IntegrityReport

_REDACT_IMAGE_NONE = int(getattr(fitz, "PDF_REDACT_IMAGE_NONE", 0))
_REDACT_LINE_ART_NONE = int(getattr(fitz, "PDF_REDACT_LINE_ART_NONE", 0))
_REDACT_TEXT_REMOVE = int(getattr(fitz, "PDF_REDACT_TEXT_REMOVE", 0))

_FONT_FILES: dict[str, dict[tuple[bool, bool], str]] = {
    "sans": {
        (False, False): "LiberationSans-Regular.ttf",
        (True, False): "LiberationSans-Bold.ttf",
        (False, True): "LiberationSans-Italic.ttf",
        (True, True): "LiberationSans-BoldItalic.ttf",
    },
    "serif": {
        (False, False): "LiberationSerif-Regular.ttf",
        (True, False): "LiberationSerif-Bold.ttf",
        (False, True): "LiberationSerif-Italic.ttf",
        (True, True): "LiberationSerif-BoldItalic.ttf",
    },
    "mono": {
        (False, False): "LiberationMono-Regular.ttf",
        (True, False): "LiberationMono-Bold.ttf",
        (False, True): "LiberationMono-Italic.ttf",
        (True, True): "LiberationMono-BoldItalic.ttf",
    },
}
_FONT_ALIASES = {
    "sans": "TFFSans",
    "serif": "TFFSerif",
    "mono": "TFFMono",
}
_STYLE_SUFFIX = {(False, False): "R", (True, False): "B", (False, True): "I", (True, True): "BI"}
_BASE14 = {
    ("sans", False, False): "helv",
    ("sans", True, False): "hebo",
    ("sans", False, True): "heit",
    ("sans", True, True): "hebi",
    ("serif", False, False): "tiro",
    ("serif", True, False): "tibo",
    ("serif", False, True): "tiit",
    ("serif", True, True): "tibi",
    ("mono", False, False): "cour",
    ("mono", True, False): "cobo",
    ("mono", False, True): "coit",
    ("mono", True, True): "cobi",
}

_MONO_KEYS = ("mono", "courier", "consol", "menlo", "monaco", "typewriter", "code", "cmtt")
_SANS_KEYS = (
    "sans", "arial", "helv", "calibri", "verdana", "tahoma", "segoe", "roboto", "inter",
    "lato", "open sans", "futura", "gill", "avenir", "franklin", "gothic", "grotesk",
    "myriad", "corbel", "candara", "trebuchet", "frutiger", "univers", "optima",
)
_SERIF_KEYS = (
    "serif", "times", "georgia", "garamond", "cambria", "palatino", "baskerville",
    "minion", "book", "roman", "tiro", "schoolbook", "didot", "bodoni", "cochin",
    "caslon", "constantia", "baskerville", "cambria", "garalde", "antiqua",
)


@dataclass(frozen=True)
class _FontChoice:
    alias: str
    filename: str | None


def _classify_font(font_name: str, flags: int, bold: bool = False, italic: bool = False) -> tuple[str, bool, bool]:
    lower = (font_name or "").lower()
    # Retire un éventuel préfixe de sous-ensemble PDF (« ABCDEF+TimesNewRoman »).
    if "+" in lower:
        lower = lower.split("+", 1)[1]
    is_bold = bold or bool(flags & 16) or any(k in lower for k in ("bold", "black", "heavy", "semibold", "demi"))
    is_italic = italic or bool(flags & 2) or any(k in lower for k in ("italic", "oblique"))
    family = "sans"
    if any(k in lower for k in _MONO_KEYS):
        family = "mono"
    elif any(k in lower for k in _SANS_KEYS):
        family = "sans"
    elif any(k in lower for k in _SERIF_KEYS):
        family = "serif"
    elif flags & 8:
        family = "mono"
    elif flags & 4:
        family = "serif"
    else:
        # Certaines polices nommées « MinionPro », « GaramondPro »… sont déjà couvertes.
        family = "sans"
    return family, is_bold, is_italic


def _resolve_font(family: str, bold: bool, italic: bool, fonts_dir: Path) -> _FontChoice:
    filename = _FONT_FILES.get(family, _FONT_FILES["sans"]).get((bold, italic))
    alias = _FONT_ALIASES.get(family, "TFFSans") + _STYLE_SUFFIX[(bold, italic)]
    if filename:
        path = fonts_dir / filename
        if path.is_file():
            return _FontChoice(alias=alias, filename=str(path))
    return _FontChoice(alias=_BASE14[(family, bold, italic)], filename=None)


def _color_to_rgb(color_int: int) -> tuple[float, float, float]:
    color_int = int(color_int) & 0xFFFFFF
    return (
        ((color_int >> 16) & 255) / 255.0,
        ((color_int >> 8) & 255) / 255.0,
        (color_int & 255) / 255.0,
    )


def _hex_to_rgb(value: str) -> tuple[float, float, float]:
    raw = value.strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return (int(raw[0:2], 16) / 255.0, int(raw[2:4], 16) / 255.0, int(raw[4:6], 16) / 255.0)
    return (1.0, 1.0, 1.0)


def _join_lines(lines: list[str]) -> str:
    if not lines:
        return ""
    out = lines[0]
    for nxt in lines[1:]:
        if out.endswith("-") and not out.endswith(" -") and len(out) >= 2 and out[-2].isalpha() and nxt[:1].islower():
            out = out[:-1] + nxt
        else:
            out += " " + nxt
    return " ".join(out.split())


def _infer_align(line_rects: list[tuple[float, float, float, float]], bbox: tuple[float, float, float, float], page_width: float) -> int:
    x0, y0, x1, y1 = bbox
    width = max(1e-6, x1 - x0)
    rects = [r for r in line_rects if r[2] > r[0] + 0.5]
    if len(rects) >= 2:
        centers = [(r[0] + r[2]) / 2.0 for r in rects]
        lefts = [r[0] for r in rects]
        rights = [r[2] for r in rects]
        centers_spread = max(centers) - min(centers)
        widths_vary = max(rights) - min(lefts) > 2.5
        block_center = (x0 + x1) / 2.0
        if centers_spread <= 2.5 and (
            widths_vary
            or (width < 0.82 * page_width and abs(block_center - page_width / 2.0) <= max(8.0, 0.04 * page_width))
        ):
            return 1
        if max(rights) - min(rights) <= 2.5 and max(lefts) - min(lefts) > 2.5:
            return 2
    if width < 0.86 * page_width:
        center = (x0 + x1) / 2.0
        if abs(center - page_width / 2.0) <= max(9.0, 0.035 * page_width) and x0 > 0.08 * page_width:
            return 1
        if x1 >= 0.92 * page_width and x0 >= 0.42 * page_width:
            return 2
    return 0


def _block_base_from_lines(
    lines: list[dict[str, Any]],
    block_bbox: list[float],
    page_width: float,
) -> dict[str, Any] | None:
    line_texts: list[str] = []
    spans_for_style: list[dict[str, Any]] = []
    line_rects: list[tuple[float, float, float, float]] = []
    for line in lines:
        spans = line.get("spans", []) or []
        text = "".join(str(s.get("text", "")) for s in spans).strip()
        if not text:
            continue
        line_texts.append(text)
        line_rects.append(tuple(float(v) for v in line.get("bbox", block_bbox)))  # type: ignore[arg-type]
        for span in spans:
            if str(span.get("text", "")).strip():
                spans_for_style.append(span)
    text = _join_lines(line_texts)
    if not text:
        return None

    total_weight = 0
    size_sum = 0.0
    color_weights: Counter[int] = Counter()
    dominant_span = spans_for_style[0] if spans_for_style else {}
    dominant_weight = -1
    for span in spans_for_style:
        weight = max(1, len(str(span.get("text", "")).strip()))
        size_sum += float(span.get("size", 11.0)) * weight
        color_weights[int(span.get("color", 0))] += weight
        if weight > dominant_weight:
            dominant_weight = weight
            dominant_span = span
    total_weight = sum(max(1, len(str(s.get("text", "")).strip())) for s in spans_for_style) or 1
    size = size_sum / total_weight
    color = color_weights.most_common(1)[0][0] if color_weights else 0
    font_name = str(dominant_span.get("font", "Helvetica"))
    flags = int(dominant_span.get("flags", 0))
    family, bold, italic = _classify_font(font_name, flags)
    bbox = tuple(float(v) for v in block_bbox)
    align = _infer_align(line_rects, bbox, page_width)
    # Estimation du facteur d'interligne d'origine (indicatif, non bloquant).
    lineheight = 1.2
    if len(line_rects) >= 2 and size > 0:
        gaps = []
        for a, b in zip(line_rects, line_rects[1:]):
            gaps.append((b[1] - a[1]) / size)
        gaps = [g for g in gaps if 0.6 <= g <= 2.5]
        if gaps:
            gaps.sort()
            lineheight = max(1.0, min(2.0, gaps[len(gaps) // 2]))
    return {
        "text": text,
        "bbox": list(bbox),
        "style": {
            "font": font_name,
            "family": family,
            "bold": bold,
            "italic": italic,
            "flags": flags,
            "size": round(max(4.0, size), 2),
            "color": color,
            "align": align,
            "lineheight": round(lineheight, 2),
        },
        "ocr": False,
    }


def _raw_text_blocks(page) -> tuple[list[dict[str, Any]], int]:
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    try:
        raw = page.get_text("dict", flags=flags, sort=True)
    except TypeError:  # pragma: no cover - compatibilité anciennes versions
        raw = page.get_text("dict", flags=flags)
    blocks: list[dict[str, Any]] = []
    alpha_count = 0
    page_width = float(page.rect.width)
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        spec = _block_base_from_lines(block.get("lines", []) or [], block.get("bbox", [0, 0, 0, 0]), page_width)
        if spec is None:
            continue
        alpha_count += sum(1 for ch in spec["text"] if ch.isalnum())
        blocks.append(spec)
    return blocks, alpha_count


def _ocr_block_to_spec(block: OcrBlock, page_width: float) -> dict[str, Any] | None:
    text = " ".join(block.text.split())
    if not text:
        return None
    x0, y0, x1, y1 = block.bbox
    height = max(1.0, y1 - y0)
    line_count = max(1, getattr(block, "line_count", 1))
    line_rects = list(getattr(block, "line_bboxes", ()) or ())
    size = max(5.5, min(20.0, (height / line_count) * 0.82))
    align = _infer_align(line_rects, block.bbox, page_width) if line_rects else 0
    if not line_rects and width_is_centered(block.bbox, page_width):
        align = 1
    return {
        "text": text,
        "bbox": [x0, y0, x1, y1],
        "style": {
            "font": "OCR",
            "family": "sans",
            "bold": False,
            "italic": False,
            "flags": 0,
            "size": round(size, 2),
            "color": 0,
            "align": align,
            "lineheight": 1.25,
        },
        "ocr": True,
    }


def width_is_centered(bbox: list[float] | tuple[float, float, float, float], page_width: float) -> bool:
    x0, _y0, x1, _y1 = bbox
    width = x1 - x0
    center = (x0 + x1) / 2.0
    return width < 0.72 * page_width and abs(center - page_width / 2.0) <= max(8.0, 0.035 * page_width)


def _page_has_visuals(page) -> bool:
    try:
        if page.get_images(full=True):
            return True
    except Exception:
        pass
    try:
        return bool(page.get_drawings())
    except Exception:
        return False


def _normalize_rect(rect) -> tuple[float, float, float, float]:
    r = fitz.Rect(rect)
    r.normalize()
    return (r.x0, r.y0, r.x1, r.y1)


def _is_blank_or_nontext(text: str) -> bool:
    return not any(ch.isalpha() for ch in text)


class PdfEngine(FormatEngine):
    format_id = "pdf"
    label = "PDF"
    description = "Document .pdf : extraction par page, OCR si page scannée, réinjection fidèle."
    extensions = (".pdf",)
    media_type = "application/pdf"
    preservation = "Images, dimensions de pages et positions des blocs conservées"

    # -- extraction ---------------------------------------------------------

    def extract(self, ctx: ExtractContext) -> ExtractResult:
        try:
            doc = fitz.open(ctx.source_path)
        except Exception as exc:
            raise ValueError(f"PDF illisible ou corrompu : {exc}") from exc
        warnings: list[str] = []
        ocr_pages: list[int] = []
        blank_pages: list[int] = []
        images_total = 0
        page_count = 0
        try:
            if getattr(doc, "needs_pass", False):
                raise ValueError(
                    "Ce PDF est protégé par un mot de passe : retirez la protection avant de le traduire."
                )
            page_count = int(doc.page_count)
            if page_count == 0:
                raise ValueError("Ce PDF ne contient aucune page.")
            pages_dir = ctx.work_dir / "pdf" / "pages"
            pages_dir.mkdir(parents=True, exist_ok=True)
            for page_index in range(page_count):
                page_number = page_index + 1
                page = doc.load_page(page_index)
                try:
                    images_total += len(page.get_images(full=True))
                except Exception:
                    pass
                raw_blocks, alpha_count = _raw_text_blocks(page)
                is_scanned = alpha_count < ctx.settings.scanned_page_min_chars
                blocks: list[dict[str, Any]] = []
                ocr_used = False
                if is_scanned and _page_has_visuals(page):
                    ocr_blocks = ocr_page(
                        page,
                        page_number=page_number,
                        source_lang=ctx.source_lang,
                        settings=ctx.settings,
                    )
                    ocr_used = True
                    for ocr_block in ocr_blocks:
                        if _is_blank_or_nontext(ocr_block.text):
                            continue
                        spec = _ocr_block_to_spec(ocr_block, float(page.rect.width))
                        if spec is not None:
                            blocks.append(spec)
                    if not blocks:
                        warnings.append(
                            f"Page {page_number} : OCR exécuté mais aucun texte exploitable détecté."
                        )
                elif not is_scanned:
                    blocks = [b for b in raw_blocks if not _is_blank_or_nontext(b["text"])]
                else:
                    blank_pages.append(page_number)

                if not blocks:
                    continue
                page_specs: list[dict[str, Any]] = []
                for ordinal, spec in enumerate(blocks):
                    segment_id = f"pdf:p{page_number:05d}:b{ordinal:03d}"
                    segment = ctx.add(
                        segment_id,
                        spec["text"],
                        locator={"page": page_number, "block": ordinal, "ocr": ocr_used},
                        label=f"Page {page_number}",
                        page=page_number,
                    )
                    if segment is None:
                        continue
                    page_specs.append({"id": segment_id, **spec})
                if not page_specs:
                    continue
                if ocr_used:
                    ocr_pages.append(page_number)
                ctx.save_json(
                    f"pdf/pages/{page_number:05d}.json",
                    {
                        "page": page_number,
                        "width": float(page.rect.width),
                        "height": float(page.rect.height),
                        "ocr": ocr_used,
                        "blocks": page_specs,
                    },
                )
            ctx.save_json(
                "pdf_meta.json",
                {
                    "page_count": page_count,
                    "ocr_pages": ocr_pages,
                    "blank_pages": blank_pages,
                    "segment_count": ctx.sink.count,
                },
            )
        finally:
            doc.close()

        if ocr_pages:
            warnings.insert(
                0,
                f"OCR appliqué aux pages scannées : {', '.join(str(p) for p in ocr_pages[:12])}"
                + ("…" if len(ocr_pages) > 12 else "")
                + ". Le texte français est réinjecté sur les zones d'origine, images conservées.",
            )
        if ctx.sink.count == 0:
            warnings.append("Aucun texte traduisible détecté dans ce PDF.")
        return ctx.build_result(
            summary=(
                f"PDF · {page_count} page(s) · {ctx.sink.count} bloc(s) de texte"
                + (f" · OCR sur {len(ocr_pages)} page(s)" if ocr_pages else "")
            ),
            kind="pdf",
            total_pages=page_count,
            images_total=images_total,
            assets_total=images_total,
            warnings=warnings,
        )

    # -- reconstruction -----------------------------------------------------

    def _image_fingerprints(self, doc) -> list[tuple]:
        pages: list[tuple] = []
        for page in doc:
            cache: dict[int, str] = {}
            items: list[tuple] = []
            try:
                images = page.get_images(full=True)
            except Exception:
                images = []
            for img in images:
                xref = int(img[0])
                if xref not in cache:
                    try:
                        info = doc.extract_image(xref)
                        data = info.get("image", b"")
                        smask = img[1] if len(img) > 1 else 0
                        smask_data = b""
                        if smask:
                            try:
                                smask_data = doc.extract_image(int(smask)).get("image", b"")
                            except Exception:
                                smask_data = b"?"
                        signature = hashlib.sha256()
                        signature.update(data)
                        signature.update(b"|smask|")
                        signature.update(smask_data)
                        signature.update(f"|{info.get('width')}x{info.get('height')}|{img[4] if len(img) > 4 else ''}".encode())
                        cache[xref] = signature.hexdigest()
                    except Exception:
                        cache[xref] = f"unreadable:{xref}"
                placement: tuple = ()
                try:
                    placement = tuple(
                        (round(float(r.x0), 2), round(float(r.y0), 2), round(float(r.x1), 2), round(float(r.y1), 2))
                        for r in page.get_image_rects(xref)
                    )
                except Exception:
                    placement = ()
                items.append((cache[xref], placement, int(img[2]), int(img[3])))
            pages.append(tuple(items))
        return pages

    def rebuild(self, ctx: RebuildContext) -> RebuildResult:
        meta = ctx.load_json("pdf_meta.json")
        page_count = int(meta["page_count"])
        try:
            doc = fitz.open(ctx.source_path)
        except Exception as exc:
            raise RebuildError(f"Impossible de rouvrir le PDF source : {exc}") from exc
        before_images = self._image_fingerprints(doc)
        before_rects = [
            (round(float(doc.load_page(i).rect.width), 2), round(float(doc.load_page(i).rect.height), 2))
            for i in range(page_count)
        ]
        used = 0
        warnings: list[str] = []
        pages_dir = ctx.work_dir / "pdf" / "pages"
        ctx.output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = ctx.output_path.with_suffix(ctx.output_path.suffix + ".tmp")
        try:
            for page_index in range(min(page_count, int(doc.page_count))):
                page_file = pages_dir / f"{page_index + 1:05d}.json"
                if not page_file.is_file():
                    continue
                page_meta = json.loads(page_file.read_text(encoding="utf-8"))
                page = doc.load_page(page_index)
                blocks = page_meta.get("blocks", [])
                digital_blocks = [b for b in blocks if not b.get("ocr")]
                ocr_blocks = [b for b in blocks if b.get("ocr")]

                if digital_blocks:
                    # 1. Supprimer le texte d'origine sans toucher aux images ni aux tracés.
                    for block in digital_blocks:
                        rect = fitz.Rect(block["bbox"])
                        rect.normalize()
                        page.add_redact_annot(rect)
                    try:
                        page.apply_redactions(
                            images=_REDACT_IMAGE_NONE,
                            graphics=_REDACT_LINE_ART_NONE,
                            text=_REDACT_TEXT_REMOVE,
                        )
                    except TypeError:  # pragma: no cover - compatibilité anciennes signatures
                        page.apply_redactions(images=_REDACT_IMAGE_NONE)

                if ocr_blocks:
                    # 2. Pages scannées : masquer le texte d'origine par un fond
                    #    de couleur dominante, puis réinjecter le français.
                    fallback = _hex_to_rgb(ctx.settings.scanned_background_fallback)
                    for block in ocr_blocks:
                        rect = fitz.Rect(block["bbox"])
                        rect.normalize()
                        background = self._sample_background(page, rect, fallback)
                        padded = fitz.Rect(rect.x0 - 0.6, rect.y0 - 0.6, rect.x1 + 0.6, rect.y1 + 0.6) & page.rect
                        page.draw_rect(padded, color=None, fill=background, overlay=True)

                # 3. Réinjecter chaque traduction dans sa zone d'origine.
                for block in blocks:
                    translated = ctx.tr(block["id"])
                    self._insert_fitted(page, fitz.Rect(block["bbox"]), translated, block["style"], ctx.settings)
                    used += 1

            if used != meta["segment_count"]:
                raise DocumentIntegrityError(
                    f"Blocs PDF traduits ({used}) différents des blocs extraits ({meta['segment_count']})."
                )
            if doc.page_count != page_count:
                raise DocumentIntegrityError("Le nombre de pages du PDF reconstruit a changé.")
            doc.save(tmp_path, garbage=0, deflate=True)
        except Exception:
            try:
                doc.close()
            except Exception:
                pass
            tmp_path.unlink(missing_ok=True)
            raise
        doc.close()

        # 4. Vérification d'intégrité après sauvegarde.
        try:
            out_doc = fitz.open(tmp_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise DocumentIntegrityError(f"Le PDF reconstruit est illisible : {exc}") from exc
        try:
            if out_doc.page_count != page_count:
                raise DocumentIntegrityError("Le nombre de pages du PDF reconstruit diffère de l'original.")
            after_rects = [
                (round(float(out_doc.load_page(i).rect.width), 2), round(float(out_doc.load_page(i).rect.height), 2))
                for i in range(page_count)
            ]
            after_images = self._image_fingerprints(out_doc)
        finally:
            out_doc.close()
        if after_rects != before_rects:
            tmp_path.unlink(missing_ok=True)
            raise DocumentIntegrityError("Les dimensions d'une ou plusieurs pages PDF ont été modifiées.")
        if after_images != before_images:
            tmp_path.unlink(missing_ok=True)
            raise DocumentIntegrityError(
                "Intégrité PDF compromise : les données ou placements d'images ont changé."
            )
        tmp_path.replace(ctx.output_path)
        images_total = sum(len(items) for items in before_images)
        return RebuildResult(
            integrity=IntegrityReport(
                verified=True,
                assets_total=images_total,
                assets_unchanged=images_total,
                images_total=images_total,
                images_unchanged=images_total,
                notes=[
                    "Empreintes SHA-256 des images et de leurs placements identiques avant/après.",
                    "Dimensions de toutes les pages inchangées.",
                ],
            ),
            warnings=warnings,
        )

    @staticmethod
    def _sample_background(page, rect, fallback: tuple[float, float, float]) -> tuple[float, float, float]:
        """Couleur dominante d'une zone (fond d'une page scannée)."""
        try:
            clip = fitz.Rect(rect) & page.rect
            if clip.is_empty or clip.width <= 0 or clip.height <= 0:
                return fallback
            pix = page.get_pixmap(clip=clip, dpi=36, colorspace=fitz.csRGB, alpha=False)
            samples = pix.samples
            n = pix.n
            total = pix.width * pix.height
            if total <= 0 or n < 3:
                return fallback
            budgets: Counter[tuple[int, int, int]] = Counter()
            sums: dict[tuple[int, int, int], list[int]] = {}
            step = max(1, total // 3000)
            for idx in range(0, total, step):
                off = idx * n
                r, g, b = samples[off], samples[off + 1], samples[off + 2]
                key = (r // 8, g // 8, b // 8)
                budgets[key] += 1
                acc = sums.setdefault(key, [0, 0, 0, 0])
                acc[0] += r
                acc[1] += g
                acc[2] += b
                acc[3] += 1
            (best_key, _count) = budgets.most_common(1)[0]
            acc = sums[best_key]
            return (acc[0] / acc[3] / 255.0, acc[1] / acc[3] / 255.0, acc[2] / acc[3] / 255.0)
        except Exception:
            return fallback

    def _try_textbox(self, page, rect, text: str, size: float, font: _FontChoice, color, align: int) -> float:
        kwargs: dict[str, Any] = {
            "fontsize": size,
            "fontname": font.alias,
            "color": color,
            "align": align,
            "overlay": True,
        }
        if font.filename:
            kwargs["fontfile"] = font.filename
        return float(page.insert_textbox(rect, text, **kwargs))

    def _insert_fitted(
        self,
        page,
        rect,
        text: str,
        style: dict[str, Any],
        settings: Settings,
    ) -> None:
        family, bold, italic = _classify_font(
            str(style.get("font", "")),
            int(style.get("flags", 0)),
            bool(style.get("bold", False)),
            bool(style.get("italic", False)),
        )
        font = _resolve_font(family, bold, italic, settings.fonts_dir)
        color = _color_to_rgb(int(style.get("color", 0)))
        align = int(style.get("align", 0)) % 4
        original_size = float(style.get("size", 11.0))
        original_size = max(4.0, min(96.0, original_size))
        page_rect = page.rect

        base = fitz.Rect(rect)
        base.normalize()
        base &= page_rect
        if base.is_empty or base.width < 1.0 or base.height < 1.0:
            # Bloc dégénéré : on ouvre une boîte minimale autour de la position.
            r = fitz.Rect(rect)
            r.normalize()
            base = fitz.Rect(r.x0, r.y0, max(r.x1, r.x0 + 20.0), max(r.y1, r.y0 + original_size))
            base &= page_rect

        soft_min = max(4.2, original_size * 0.62)
        # 1. Réduire progressivement la police dans la zone d'origine.
        size = original_size
        attempt_sizes: list[float] = []
        while size > soft_min + 1e-6 and len(attempt_sizes) < 16:
            attempt_sizes.append(round(size, 2))
            size *= 0.93
        if not attempt_sizes or abs(attempt_sizes[-1] - soft_min) > 0.02:
            attempt_sizes.append(round(soft_min, 2))

        last_rc = -1.0
        for candidate in attempt_sizes:
            rc = self._try_textbox(page, base, text, candidate, font, color, align)
            if rc >= 0:
                return
            last_rc = rc

        # 2. La zone est trop petite : agrandir la hauteur (vers le bas puis le
        #    haut) tout en restant dans la page, avec des polices plus petites.
        shrink_factors = [1.0, 0.86, 0.72, 0.6, 0.5]
        for factor in shrink_factors:
            candidate_size = max(3.2, soft_min * factor)
            if candidate_size > original_size:
                candidate_size = original_size
            rc0 = self._try_textbox(page, base, text, candidate_size, font, color, align)
            if rc0 >= 0:
                return
            needed = max(2.0, -rc0 + 1.5, -last_rc + 1.5 if last_rc < 0 else 2.0)
            candidates: list[Any] = []
            down = fitz.Rect(base)
            down.y1 = min(page_rect.y1 - 1.0, base.y1 + needed)
            candidates.append(down)
            up = fitz.Rect(base)
            up.y0 = max(page_rect.y0 + 1.0, base.y0 - needed)
            candidates.append(up)
            both = fitz.Rect(base)
            half = max(1.0, needed / 2.0)
            both.y0 = max(page_rect.y0 + 1.0, base.y0 - half)
            both.y1 = min(page_rect.y1 - 1.0, base.y1 + half)
            candidates.append(both)
            # Boîte couvrant toute la largeur de page autour du bloc (cas extrêmes).
            wide = fitz.Rect(page_rect.x0 + 4.0, max(page_rect.y0 + 2.0, base.y0 - needed), page_rect.x1 - 4.0, min(page_rect.y1 - 2.0, base.y1 + needed))
            candidates.append(wide)
            for cand in candidates:
                if cand.height <= base.height + 0.25:
                    continue
                rc = self._try_textbox(page, cand, text, candidate_size, font, color, align)
                if rc >= 0:
                    return
                # Deuxième passe : étendre encore selon le dépassement signalé.
                extra = max(1.0, -rc + 1.5)
                for extra_rect in (
                    fitz.Rect(cand.x0, max(page_rect.y0 + 2.0, cand.y0 - extra), cand.x1, min(page_rect.y1 - 2.0, cand.y1 + extra)),
                    fitz.Rect(page_rect.x0 + 4.0, max(page_rect.y0 + 2.0, cand.y0 - extra), page_rect.x1 - 4.0, min(page_rect.y1 - 2.0, cand.y1)),
                ):
                    if extra_rect.height <= cand.height + 0.25:
                        continue
                    rc2 = self._try_textbox(page, extra_rect, text, candidate_size, font, color, align)
                    if rc2 >= 0:
                        return
        raise RebuildError(
            "Impossible de réinsérer entièrement un bloc traduit dans sa zone PDF "
            f"(page {page.number + 1}). Aucun texte n'a été tronqué : la reconstruction est annulée."
        )
