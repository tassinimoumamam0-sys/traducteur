"""OCR des pages PDF scannées via Tesseract (pytesseract).

Le texte OCR est regroupé en blocs/paragraphes avec des coordonnées exprimées
dans le système de points PDF (72 ppp). Ces blocs servent ensuite de zones de
réinjection pour le texte français, sans modifier les images embarquées.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass

from app.config import Settings
from app.formats.base import OcrRequiredError, OcrUnavailableError

_LANG_MAP = {
    "en": "eng", "fr": "fra", "es": "spa", "de": "deu", "it": "ita", "pt": "por",
    "nl": "nld", "ru": "rus", "ar": "ara", "zh": "chi_sim", "ja": "jpn", "ko": "kor",
    "pl": "pol", "sv": "swe", "da": "dan", "no": "nor", "fi": "fin", "cs": "ces",
    "el": "ell", "he": "heb", "tr": "tur", "ro": "ron", "hu": "hun", "uk": "ukr",
}


@dataclass(frozen=True)
class OcrBlock:
    bbox: tuple[float, float, float, float]
    text: str
    confidence: float = 0.0


def _tesseract_languages(source_lang: str, default: str) -> str:
    code = (source_lang or "auto").lower().split("-")[0]
    if code == "auto":
        return default
    return _LANG_MAP.get(code, default)


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def ocr_page(
    page,
    *,
    page_number: int,
    source_lang: str,
    settings: Settings,
) -> list[OcrBlock]:
    """OCR d'une page PyMuPDF ; lève OcrUnavailableError si Tesseract manque."""
    if not settings.ocr_enabled:
        raise OcrRequiredError(
            f"La page {page_number} est scannée (aucun texte extractible) et l'OCR est désactivé. "
            "Activez OCR_ENABLED=true ou fournissez un PDF avec couche texte."
        )
    if shutil.which("tesseract") is None:
        raise OcrUnavailableError(
            f"La page {page_number} est scannée. OCR requis, mais Tesseract n'est pas installé sur le serveur. "
            "Installez Tesseract OCR (avec les paquets de langue, ex. eng + fra), puis relancez la tâche."
        )
    try:
        import pytesseract
        from PIL import Image
    except Exception as exc:  # pragma: no cover - dépend de l'environnement
        raise OcrUnavailableError(
            "OCR indisponible : les paquets Python pytesseract et Pillow sont requis."
        ) from exc

    dpi = settings.ocr_dpi
    try:
        pix = page.get_pixmap(dpi=dpi, alpha=False, colorspace=_cs_rgb())
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    except Exception as exc:
        raise OcrUnavailableError(f"Impossible de rasteriser la page {page_number} pour l'OCR : {exc}") from exc

    langs = _tesseract_languages(source_lang, settings.ocr_default_languages)
    try:
        data = pytesseract.image_to_data(
            image,
            lang=langs,
            output_type=pytesseract.Output.DICT,
            timeout=settings.ocr_timeout_seconds,
        )
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailableError(
            "Tesseract est introuvable dans le PATH du serveur."
        ) from exc
    except pytesseract.TesseractError as exc:
        raise OcrUnavailableError(
            f"Tesseract a échoué sur la page {page_number} (langues demandées : {langs}) : {exc}"
        ) from exc
    except RuntimeError as exc:
        # pytesseract lève RuntimeError en cas de timeout.
        raise OcrRequiredError(
            f"L'OCR de la page {page_number} a dépassé le délai de {settings.ocr_timeout_seconds:.0f} s."
        ) from exc
    except Exception as exc:
        raise OcrUnavailableError(f"Erreur OCR sur la page {page_number} : {exc}") from exc

    n = len(data.get("text", []))
    if n == 0:
        return []
    width_pt = float(page.rect.width)
    height_pt = float(page.rect.height)
    scale_x = width_pt / float(pix.width) if pix.width else 1.0
    scale_y = height_pt / float(pix.height) if pix.height else 1.0

    # Regroupe les mots par (bloc, paragraphe) Tesseract.
    groups: dict[tuple[int, int], dict] = {}
    order: list[tuple[int, int]] = []
    for i in range(n):
        text = str(data["text"][i]).strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if conf < 0:
            continue
        key = (int(data["block_num"][i]), int(data["par_num"][i]))
        left = float(data["left"][i])
        top = float(data["top"][i])
        w = float(data["width"][i])
        h = float(data["height"][i])
        line_key = int(data["line_num"][i])
        if key not in groups:
            groups[key] = {"words": [], "x0": left, "y0": top, "x1": left + w, "y1": top + h, "conf": [], "lines": {}}
            order.append(key)
        group = groups[key]
        group["words"].append(text)
        group["x0"] = min(group["x0"], left)
        group["y0"] = min(group["y0"], top)
        group["x1"] = max(group["x1"], left + w)
        group["y1"] = max(group["y1"], top + h)
        group["conf"].append(conf)
        group["lines"].setdefault(line_key, []).append(text)

    blocks: list[OcrBlock] = []
    for key in order:
        group = groups[key]
        # Reconstitue le paragraphe ligne par ligne (saut de ligne entre lignes).
        line_texts = [" ".join(words) for _line, words in sorted(group["lines"].items())]
        paragraph = " ".join(line_texts)
        paragraph = " ".join(paragraph.split())
        if not paragraph:
            continue
        x0 = group["x0"] * scale_x
        y0 = group["y0"] * scale_y
        x1 = group["x1"] * scale_x
        y1 = group["y1"] * scale_y
        # Marge verticale légère pour englober les ascendantes/descendantes.
        x0 = max(0.0, x0)
        y0 = max(0.0, y0)
        x1 = min(width_pt, x1)
        y1 = min(height_pt, y1)
        if x1 <= x0 or y1 <= y0:
            continue
        blocks.append(
            OcrBlock(
                bbox=(x0, y0, x1, y1),
                text=paragraph,
                confidence=sum(group["conf"]) / max(1, len(group["conf"])),
            )
        )
    blocks.sort(key=lambda b: (round(b.bbox[1], 1), round(b.bbox[0], 1)))
    return blocks


def _cs_rgb():
    try:
        import pymupdf as fitz
        return fitz.csRGB
    except ImportError:  # pragma: no cover
        import fitz
        return fitz.csRGB
