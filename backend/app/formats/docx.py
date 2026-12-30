"""Moteur DOCX : manipulation XML des paragraphes et tableaux.

- Parties traduites : corps (`word/document.xml`), en-têtes, pieds de page,
  notes de bas de page, notes de fin et commentaires.
- Chaque paragraphe est traduit en entier puis la traduction est répartie entre
  ses `w:t` (runs) proportionnellement, au début des mots : les styles de run
  (gras, italique, couleur, police) et de paragraphe (alignement, style) sont
  conservés.
- Toutes les autres entrées du ZIP (images, styles, thème, relations,
  polices…) sont recopiées octet pour octet et vérifiées par empreinte SHA-256.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

from lxml import etree

from app.formats.base import (
    DocumentIntegrityError,
    ExtractContext,
    ExtractResult,
    FormatEngine,
    RebuildContext,
    RebuildResult,
    distribute_translation,
    split_edge_whitespace,
)
from app.models import IntegrityReport
from app.core.encoding import decode_text  # noqa: F401  (réexport pratique pour les tests)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
W_P = f"{W}p"
W_T = f"{W}t"
W_TBL = f"{W}tbl"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
DOCX_MEDIA_TYPES = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def _natural_key(name: str) -> tuple:
    return tuple(int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name))


def _paragraph_text_nodes(paragraph: etree._Element) -> list[etree._Element]:
    """Nœuds `w:t` propres au paragraphe, sans descendre dans un `w:p` imbriqué."""
    nodes: list[etree._Element] = []

    def walk(element: etree._Element) -> None:
        for child in element:
            if child.tag == W_P:
                continue  # paragraphe imbriqué (zone de texte, note…)
            if child.tag == W_T:
                nodes.append(child)
            else:
                walk(child)

    walk(paragraph)
    return nodes


def _parse_xml(data: bytes) -> etree._Element:
    parser = etree.XMLParser(
        recover=False,
        resolve_entities=False,
        no_network=True,
        huge_tree=True,
        remove_blank_text=False,
    )
    return etree.fromstring(data, parser)


def _serialize_xml(root: etree._Element) -> bytes:
    return etree.tostring(
        root,
        xml_declaration=True,
        encoding="UTF-8",
        standalone=True,
    )


def _set_t_text(node: etree._Element, text: str) -> None:
    node.text = text
    if text and (text != text.strip() or "  " in text):
        node.set(XML_SPACE, "preserve")


class DocxEngine(FormatEngine):
    format_id = "docx"
    label = "Word (DOCX)"
    description = "Document .docx : paragraphes, tableaux, en-têtes, pieds de page et notes."
    extensions = (".docx",)
    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    preservation = "Styles, polices, couleurs, images et structure OOXML inchangés"

    # -- extraction ---------------------------------------------------------

    def _select_parts(self, names: list[str]) -> list[tuple[str, str]]:
        if "word/document.xml" not in names:
            return []
        headers = sorted(
            [n for n in names if re.fullmatch(r"word/header\d*\.xml", n)], key=_natural_key
        )
        footers = sorted(
            [n for n in names if re.fullmatch(r"word/footer\d*\.xml", n)], key=_natural_key
        )
        selected: list[tuple[str, str]] = [("word/document.xml", "Corps du document")]
        for idx, name in enumerate(headers, 1):
            selected.append((name, "En-tête" if len(headers) == 1 else f"En-tête {idx}"))
        for idx, name in enumerate(footers, 1):
            selected.append((name, "Pied de page" if len(footers) == 1 else f"Pied de page {idx}"))
        if "word/footnotes.xml" in names:
            selected.append(("word/footnotes.xml", "Notes de bas de page"))
        if "word/endnotes.xml" in names:
            selected.append(("word/endnotes.xml", "Notes de fin"))
        if "word/comments.xml" in names:
            selected.append(("word/comments.xml", "Commentaires"))
        return selected

    def extract(self, ctx: ExtractContext) -> ExtractResult:
        parts_meta: list[dict] = []
        try:
            zf = zipfile.ZipFile(ctx.source_path, "r")
        except zipfile.BadZipFile as exc:
            raise ValueError("Le fichier DOCX n'est pas une archive ZIP valide.") from exc
        with zf:
            names = zf.namelist()
            parts = self._select_parts(names)
            if not parts:
                raise ValueError("Document DOCX invalide : word/document.xml est introuvable.")
            for chapter_idx, (part_path, label) in enumerate(parts, 1):
                try:
                    root = _parse_xml(zf.read(part_path))
                except etree.XMLSyntaxError as exc:
                    raise ValueError(f"XML invalide dans {part_path} : {exc}") from exc
                part_count = 0
                for para_idx, paragraph in enumerate(root.iter(W_P)):
                    text_nodes = _paragraph_text_nodes(paragraph)
                    raw_texts = [(node.text or "") for node in text_nodes]
                    full = "".join(raw_texts)
                    prefix, core, suffix = split_edge_whitespace(full)
                    if not core:
                        continue
                    segment_id = f"{part_path}#p{para_idx:05d}"
                    ctx.add(
                        segment_id,
                        core,
                        locator={"part": part_path, "paragraph": para_idx},
                        label=label,
                        chapter=chapter_idx,
                        chapter_title=label,
                    )
                    part_count += 1
                parts_meta.append({"path": part_path, "label": label, "count": part_count})
            image_entries = [n for n in names if n.startswith("word/media/") and not n.endswith("/")]
        ctx.save_json(
            "docx_meta.json",
            {"parts": parts_meta, "segment_count": ctx.sink.count, "images_total": len(image_entries)},
        )
        warnings = []
        if ctx.sink.count == 0:
            warnings.append("Aucun texte traduisible détecté dans ce document DOCX.")
        return ctx.build_result(
            summary=(
                f"Document Word · {ctx.sink.count} paragraphe(s) sur {len(parts)} partie(s) "
                f"· {len(image_entries)} image(s) protégée(s)"
            ),
            kind="docx",
            total_chapters=len(parts),
            images_total=len(image_entries),
            assets_total=len(names) - len(parts),
            warnings=warnings,
        )

    # -- reconstruction -----------------------------------------------------

    def _rebuild_part(self, data: bytes, part_path: str, ctx: RebuildContext) -> tuple[bytes, int]:
        root = _parse_xml(data)
        used = 0
        for para_idx, paragraph in enumerate(root.iter(W_P)):
            text_nodes = _paragraph_text_nodes(paragraph)
            raw_texts = [(node.text or "") for node in text_nodes]
            full = "".join(raw_texts)
            prefix, core, suffix = split_edge_whitespace(full)
            if not core:
                continue
            translated = ctx.tr(f"{part_path}#p{para_idx:05d}")
            translated_full = prefix + translated + suffix
            slices = distribute_translation(raw_texts, translated_full)
            for node, value in zip(text_nodes, slices):
                _set_t_text(node, value)
            used += 1
        return _serialize_xml(root), used

    @staticmethod
    def _copy_zip_info(info: zipfile.ZipInfo) -> zipfile.ZipInfo:
        new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
        new_info.compress_type = info.compress_type
        new_info.external_attr = info.external_attr
        new_info.internal_attr = info.internal_attr
        new_info.create_system = info.create_system
        new_info.comment = info.comment
        new_info.flag_bits = info.flag_bits & ~0x08  # pas de data descriptor en écriture directe
        return new_info

    def rebuild(self, ctx: RebuildContext) -> RebuildResult:
        meta = ctx.load_json("docx_meta.json")
        translated_parts: dict[str, bytes] = {}
        total_used = 0
        expected_per_part = {entry["path"]: entry["count"] for entry in meta["parts"]}

        with zipfile.ZipFile(ctx.source_path, "r") as source_zip:
            for part_path, _label in [(p["path"], p["label"]) for p in meta["parts"]]:
                data = source_zip.read(part_path)
                rebuilt, used = self._rebuild_part(data, part_path, ctx)
                if used != expected_per_part[part_path]:
                    raise DocumentIntegrityError(
                        f"Le nombre de paragraphes reconstruits dans {part_path} diffère de l'extraction."
                    )
                translated_parts[part_path] = rebuilt
                total_used += used

            if total_used != meta["segment_count"]:
                raise DocumentIntegrityError(
                    "Le nombre de paragraphes traduits ne correspond pas au document extrait."
                )

            ctx.output_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = ctx.output_path.with_suffix(ctx.output_path.suffix + ".tmp")
            translated_paths = set(translated_parts)
            with zipfile.ZipFile(tmp_path, "w") as out_zip:
                for info in source_zip.infolist():
                    new_info = self._copy_zip_info(info)
                    if info.filename in translated_parts:
                        out_zip.writestr(new_info, translated_parts[info.filename])
                    else:
                        with source_zip.open(info, "r") as src, out_zip.open(new_info, "w") as dst:
                            shutil.copyfileobj(src, dst, length=1024 * 1024)

            # Contrôle d'intégrité : chaque entrée non traduite doit être identique.
            assets_total = 0
            assets_unchanged = 0
            images_total = 0
            images_unchanged = 0
            with zipfile.ZipFile(tmp_path, "r") as out_zip:
                if out_zip.testzip() is not None:
                    raise DocumentIntegrityError("L'archive DOCX reconstruite est corrompue.")
                out_names = set(out_zip.namelist())
                for info in source_zip.infolist():
                    if info.filename in translated_paths:
                        continue
                    assets_total += 1
                    is_image = info.filename.startswith("word/media/") and not info.filename.endswith("/")
                    if is_image:
                        images_total += 1
                    if info.filename in out_names and out_zip.read(info.filename) == source_zip.read(info):
                        assets_unchanged += 1
                        if is_image:
                            images_unchanged += 1
            if assets_unchanged != assets_total or images_unchanged != images_total:
                tmp_path.unlink(missing_ok=True)
                raise DocumentIntegrityError(
                    "Intégrité DOCX compromise : une ressource non textuelle a été altérée."
                )
            tmp_path.replace(ctx.output_path)

        return RebuildResult(
            integrity=IntegrityReport(
                verified=True,
                assets_total=assets_total,
                assets_unchanged=assets_unchanged,
                images_total=images_total,
                images_unchanged=images_unchanged,
            )
        )
