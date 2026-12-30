"""Moteur ODT (OpenDocument Text) : paragraphes, titres, tableaux, en-têtes.

Les fichiers `content.xml` et `styles.xml` sont modifiés via lxml ; toutes les
autres entrées (images `Pictures/`, polices, paramètres, vignette, manifest)
sont recopiées octet pour octet. `mimetype` reste la première entrée, stockée
sans compression, conformément à la spécification ODF.
"""

from __future__ import annotations

import shutil
import zipfile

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

OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"

TEXT_P = f"{{{TEXT}}}p"
TEXT_H = f"{{{TEXT}}}h"
TEXT_NOTE = f"{{{TEXT}}}note"
OFFICE_ANNOTATION = f"{{{OFFICE}}}annotation"
TEXT_TRACKED = f"{{{TEXT}}}tracked-changes"
_PARA_TAGS = (TEXT_P, TEXT_H)
_NESTED_SKIP = {TEXT_P, TEXT_H, TEXT_NOTE, OFFICE_ANNOTATION}
_SKIP_ANCESTORS = {TEXT_TRACKED, OFFICE_ANNOTATION}
ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"


def _parse_xml(data: bytes) -> etree._Element:
    parser = etree.XMLParser(
        recover=False,
        resolve_entities=False,
        no_network=True,
        huge_tree=True,
        remove_blank_text=False,
    )
    return etree.fromstring(data, parser)


def _iter_paragraphs(root: etree._Element) -> list[etree._Element]:
    paragraphs: list[etree._Element] = []
    for element in root.iter(*_PARA_TAGS):
        ancestor = element.getparent()
        skip = False
        while ancestor is not None:
            if ancestor.tag in _SKIP_ANCESTORS:
                skip = True
                break
            ancestor = ancestor.getparent()
        if not skip:
            paragraphs.append(element)
    return paragraphs


def _own_text_slots(paragraph: etree._Element) -> list[tuple[etree._Element, str, str]]:
    """Retourne (élément, 'text'|'tail', valeur) pour les nœuds texte du paragraphe."""
    slots: list[tuple[etree._Element, str, str]] = []

    def add(owner: etree._Element, kind: str, value: str | None) -> None:
        # On conserve tous les emplacements (y compris vides) pour que la
        # répartition de la traduction reste stable entre extraction et rebuild.
        slots.append((owner, kind, value or ""))

    def walk(element: etree._Element) -> None:
        add(element, "text", element.text)
        for child in element:
            if isinstance(child.tag, str) and child.tag in _NESTED_SKIP:
                # Le contenu du paragraphe imbriqué, de la note ou du commentaire
                # est traité séparément ; son tail reste dans le flux courant.
                pass
            elif isinstance(child.tag, str):
                walk(child)
            add(child, "tail", child.tail)

    walk(paragraph)
    return slots


class OdtEngine(FormatEngine):
    format_id = "odt"
    label = "OpenDocument (ODT)"
    description = "Document .odt (LibreOffice Writer) : texte, tableaux, en-têtes et pieds de page."
    extensions = (".odt",)
    media_type = "application/vnd.oasis.opendocument.text"
    preservation = "Styles, images, champs et structure ODF inchangés"

    def _parts(self, names: list[str]) -> list[tuple[str, str]]:
        parts: list[tuple[str, str]] = []
        if "content.xml" in names:
            parts.append(("content.xml", "Corps du document"))
        if "styles.xml" in names:
            parts.append(("styles.xml", "En-têtes et pieds de page"))
        return parts

    def extract(self, ctx: ExtractContext) -> ExtractResult:
        try:
            zf = zipfile.ZipFile(ctx.source_path, "r")
        except zipfile.BadZipFile as exc:
            raise ValueError("Le fichier ODT n'est pas une archive ZIP valide.") from exc
        parts_meta: list[dict] = []
        with zf:
            names = zf.namelist()
            parts = self._parts(names)
            if not parts:
                raise ValueError("Document ODT invalide : content.xml est introuvable.")
            for chapter_idx, (part_path, label) in enumerate(parts, 1):
                root = _parse_xml(zf.read(part_path))
                count = 0
                for para_idx, paragraph in enumerate(_iter_paragraphs(root)):
                    slots = _own_text_slots(paragraph)
                    full = "".join(raw for _, _, raw in slots)
                    _prefix, core, _suffix = split_edge_whitespace(full)
                    if not core:
                        continue
                    ctx.add(
                        f"{part_path}#p{para_idx:05d}",
                        core,
                        locator={"part": part_path, "paragraph": para_idx},
                        label=label,
                        chapter=chapter_idx,
                        chapter_title=label,
                    )
                    count += 1
                parts_meta.append({"path": part_path, "label": label, "count": count})
            image_entries = [
                n for n in names
                if (n.startswith("Pictures/") or n.startswith("Thumbnails/")) and not n.endswith("/")
            ]
            has_mimetype = "mimetype" in names
        ctx.save_json(
            "odt_meta.json",
            {
                "parts": parts_meta,
                "segment_count": ctx.sink.count,
                "images_total": len(image_entries),
                "has_mimetype": has_mimetype,
            },
        )
        warnings = []
        if not has_mimetype:
            warnings.append("Entrée « mimetype » absente de l'archive source ; elle sera ajoutée.")
        if ctx.sink.count == 0:
            warnings.append("Aucun texte traduisible détecté dans ce document ODT.")
        return ctx.build_result(
            summary=(
                f"Document OpenDocument · {ctx.sink.count} paragraphe(s) sur {len(parts)} partie(s) "
                f"· {len(image_entries)} image(s) protégée(s)"
            ),
            kind="odt",
            total_chapters=len(parts),
            images_total=len(image_entries),
            assets_total=len(names),
            warnings=warnings,
        )

    def _rebuild_part(self, data: bytes, part_path: str, ctx: RebuildContext) -> tuple[bytes, int]:
        root = _parse_xml(data)
        used = 0
        for para_idx, paragraph in enumerate(_iter_paragraphs(root)):
            slots = _own_text_slots(paragraph)
            raws = [raw for _, _, raw in slots]
            full = "".join(raws)
            prefix, core, suffix = split_edge_whitespace(full)
            if not core:
                continue
            translated = ctx.tr(f"{part_path}#p{para_idx:05d}")
            slices = distribute_translation(raws, prefix + translated + suffix)
            for (owner, kind, _original), value in zip(slots, slices):
                if kind == "text":
                    owner.text = value if value != "" else None
                else:
                    owner.tail = value if value != "" else None
            used += 1
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8"), used

    @staticmethod
    def _zip_info(info: zipfile.ZipInfo) -> zipfile.ZipInfo:
        new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
        new_info.compress_type = info.compress_type
        new_info.external_attr = info.external_attr
        new_info.internal_attr = info.internal_attr
        new_info.create_system = info.create_system
        new_info.comment = info.comment
        new_info.flag_bits = info.flag_bits & ~0x08
        return new_info

    def rebuild(self, ctx: RebuildContext) -> RebuildResult:
        meta = ctx.load_json("odt_meta.json")
        translated_parts: dict[str, bytes] = {}
        expected = {entry["path"]: entry["count"] for entry in meta["parts"]}
        total_used = 0

        with zipfile.ZipFile(ctx.source_path, "r") as source_zip:
            for part_path in [p["path"] for p in meta["parts"]]:
                rebuilt, used = self._rebuild_part(source_zip.read(part_path), part_path, ctx)
                if used != expected[part_path]:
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
            source_infos = source_zip.infolist()
            has_mimetype = any(info.filename == "mimetype" for info in source_infos)

            with zipfile.ZipFile(tmp_path, "w") as out_zip:
                # 1. mimetype en premier, sans compression.
                if has_mimetype:
                    mt_info = next(info for info in source_infos if info.filename == "mimetype")
                    mt_new = self._zip_info(mt_info)
                    mt_new.compress_type = zipfile.ZIP_STORED
                    out_zip.writestr(mt_new, source_zip.read("mimetype"))
                else:
                    mt_new = zipfile.ZipInfo("mimetype", date_time=(1980, 1, 1, 0, 0, 0))
                    mt_new.compress_type = zipfile.ZIP_STORED
                    out_zip.writestr(mt_new, ODT_MIMETYPE.encode("ascii"))

                for info in source_infos:
                    if info.filename == "mimetype":
                        continue
                    new_info = self._zip_info(info)
                    if info.filename in translated_parts:
                        out_zip.writestr(new_info, translated_parts[info.filename])
                    else:
                        with source_zip.open(info, "r") as src, out_zip.open(new_info, "w") as dst:
                            shutil.copyfileobj(src, dst, length=1024 * 1024)

            assets_total = 0
            assets_unchanged = 0
            images_total = 0
            images_unchanged = 0
            translated_paths = set(translated_parts)
            with zipfile.ZipFile(tmp_path, "r") as out_zip:
                if out_zip.testzip() is not None:
                    raise DocumentIntegrityError("L'archive ODT reconstruite est corrompue.")
                first_info = out_zip.infolist()[0]
                if first_info.filename != "mimetype" or first_info.compress_type != zipfile.ZIP_STORED:
                    raise DocumentIntegrityError("L'entrée mimetype ODT n'est pas conforme (premier + stocké).")
                out_names = set(out_zip.namelist())
                for info in source_infos:
                    if info.filename in translated_paths or info.filename == "mimetype":
                        continue
                    assets_total += 1
                    is_image = (
                        info.filename.startswith("Pictures/")
                        or info.filename.startswith("Thumbnails/")
                    ) and not info.filename.endswith("/")
                    if is_image:
                        images_total += 1
                    if info.filename in out_names and out_zip.read(info.filename) == source_zip.read(info):
                        assets_unchanged += 1
                        if is_image:
                            images_unchanged += 1
            if assets_unchanged != assets_total or images_unchanged != images_total:
                tmp_path.unlink(missing_ok=True)
                raise DocumentIntegrityError(
                    "Intégrité ODT compromise : une ressource non textuelle a été altérée."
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
