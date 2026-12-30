"""Moteur EPUB : XHTML/OPF/NCX traduits, médias et CSS intacts.

- Tous les documents XHTML du manifeste sont traités (ordre du spine puis
  documents annexes), avec lxml en XML strict ou repli BeautifulSoup.
- Le NCX et les métadonnées Dublin Core (titre, description, sujets) de l'OPF
  sont traduits.
- Les images, CSS, polices, JS et autres ressources sont recopiées octet pour
  octet ; `mimetype` reste la première entrée, non compressée.
"""

from __future__ import annotations

import posixpath
import shutil
import zipfile
from typing import Any
from urllib.parse import unquote

from bs4 import BeautifulSoup
from lxml import etree

from app.core.encoding import decode_text
from app.core.html_dom import (
    extract_html,
    extract_xhtml,
    parse_xhtml,
    rebuild_html,
    rebuild_xhtml,
)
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

DC_NS = "http://purl.org/dc/elements/1.1/"
NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
EPUB_MIMETYPE = b"application/epub+zip"
_HTML_MEDIA_TYPES = {"application/xhtml+xml", "text/html", "application/x-dtbook+xml"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".tif", ".tiff", ".avif"}
_META_TAGS = {"title", "description", "subject"}


def _local(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        tag = tag.rsplit("}", 1)[1]
    return tag.lower()


def _ns(tag: object) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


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
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def _resolve_href(base_zip_path: str, href: str, names: set[str]) -> str | None:
    raw = href.split("#", 1)[0]
    if not raw:
        return None
    base_dir = posixpath.dirname(base_zip_path)
    candidates = [unquote(raw), raw]
    for candidate in candidates:
        joined = posixpath.normpath(posixpath.join(base_dir, candidate))
        joined = joined.lstrip("/")
        if joined in names:
            return joined
        direct = posixpath.normpath(candidate.lstrip("/"))
        if direct in names:
            return direct
    return None


def _fallback_label(data: bytes) -> str:
    try:
        text, _encoding = decode_text(data)
    except Exception:
        return ""
    soup = BeautifulSoup(text, "html.parser")
    if soup.title and soup.title.get_text(strip=True):
        return soup.title.get_text(" ", strip=True)[:90]
    for level in ("h1", "h2", "h3"):
        node = soup.find(level)
        if node and node.get_text(strip=True):
            return node.get_text(" ", strip=True)[:90]
    return ""


def _parse_opf_structure(opf_root: etree._Element, names: set[str], opf_path: str) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    manifest_items: list[dict[str, Any]] = []
    manifest_by_id: dict[str, dict[str, Any]] = {}
    spine_ids: list[str] = []
    ncx_id: str | None = None

    manifest_el = next((el for el in opf_root.iter() if _local(el.tag) == "manifest"), None)
    if manifest_el is not None:
        for item in manifest_el:
            if _local(item.tag) != "item":
                continue
            item_id = item.get("id") or ""
            href = item.get("href") or ""
            media_type = (item.get("media-type") or "").lower()
            properties = (item.get("properties") or "").split()
            zip_path = _resolve_href(opf_path, href, names)
            entry = {
                "id": item_id,
                "href": href,
                "media_type": media_type,
                "properties": properties,
                "zip_path": zip_path,
            }
            manifest_items.append(entry)
            if item_id:
                manifest_by_id[item_id] = entry

    spine_el = next((el for el in opf_root.iter() if _local(el.tag) == "spine"), None)
    if spine_el is not None:
        ncx_id = spine_el.get("toc")
        for itemref in spine_el:
            if _local(itemref.tag) != "itemref":
                continue
            idref = itemref.get("idref") or ""
            if idref:
                spine_ids.append(idref)

    return manifest_items, spine_ids, ([ncx_id] if ncx_id else [])


def _ncx_labels(ncx_data: bytes, ncx_path: str, names: set[str]) -> tuple[dict[str, str], list[etree._Element]]:
    """Retourne (chemin_xhtml -> libellé, éléments text du NCX dans l'ordre)."""
    try:
        root = _parse_xml(ncx_data)
    except etree.XMLSyntaxError:
        return {}, []
    mapping: dict[str, str] = {}
    for nav_point in root.iter():
        if _local(nav_point.tag) != "navpoint":
            continue
        label = next((c for c in nav_point.iter() if _local(c.tag) == "navlabel"), None)
        text_el = None
        if label is not None:
            text_el = next((c for c in label.iter() if _local(c.tag) == "text"), None)
        content_el = next((c for c in nav_point if _local(c.tag) == "content"), None)
        if text_el is None or content_el is None:
            continue
        label_text = " ".join((text_el.text or "").split())
        src = content_el.get("src") or ""
        target = _resolve_href(ncx_path, src, names)
        if target and label_text and target not in mapping:
            mapping[target] = label_text[:90]
    return mapping, []


def _ncx_text_elements(root: etree._Element) -> list[etree._Element]:
    """Éléments `<text>` porteurs de texte du NCX : titres de navigation et docTitle."""
    elements: list[etree._Element] = []
    for el in root.iter():
        if _local(el.tag) != "text":
            continue
        parent = el.getparent()
        if parent is not None and _local(parent.tag) in {"navlabel", "doctitle"}:
            elements.append(el)
    return elements


def _opf_meta_elements(root: etree._Element) -> list[etree._Element]:
    metadata = next((el for el in root.iter() if _local(el.tag) == "metadata"), None)
    if metadata is None:
        return []
    result: list[etree._Element] = []
    for el in metadata.iter():
        if not isinstance(el.tag, str) or el is metadata:
            continue
        if _local(el.tag) in _META_TAGS and _ns(el.tag) == DC_NS:
            result.append(el)
    return result


def _choose_html_mode(data: bytes) -> str:
    try:
        tree = parse_xhtml(data)
        if _local(tree.getroot().tag) == "html":
            return "xhtml"
    except Exception:
        pass
    return "html"


class EpubEngine(FormatEngine):
    format_id = "epub"
    label = "EPUB"
    description = "Livre numérique .epub (EPUB 2/3) : chapitres XHTML, OPF, NCX, CSS et médias."
    extensions = (".epub",)
    media_type = "application/epub+zip"
    preservation = "Images, CSS, polices et structure du livre strictement inchangés"

    # -- extraction ---------------------------------------------------------

    def _process_xhtml_doc(
        self,
        ctx: ExtractContext,
        *,
        zip_path: str,
        mode: str,
        scope: str,
        chapter: int | None,
        chapter_title: str | None,
        label: str,
    ) -> dict[str, Any]:
        zf: zipfile.ZipFile = ctx._zf  # type: ignore[attr-defined]
        data = zf.read(zip_path)
        entry: dict[str, Any] = {
            "zip_path": zip_path,
            "mode": mode,
            "scope": scope,
            "chapter": chapter,
            "label": label,
            "count": 0,
        }

        def add(segment_id: str, core: str) -> None:
            if ctx.add(
                segment_id,
                core,
                locator={"file": zip_path},
                label=label,
                chapter=chapter,
                chapter_title=chapter_title,
            ):
                entry["count"] += 1

        if mode == "xhtml":
            extract_xhtml(data, add, scope)
        else:
            html, encoding = decode_text(data)
            entry["encoding"] = encoding
            extract_html(html, add, scope)
        return entry

    def extract(self, ctx: ExtractContext) -> ExtractResult:
        try:
            zf = zipfile.ZipFile(ctx.source_path, "r")
        except zipfile.BadZipFile as exc:
            raise ValueError("Le fichier EPUB n'est pas une archive ZIP valide.") from exc
        warnings: list[str] = []
        html_docs: list[dict[str, Any]] = []
        with zf:
            ctx._zf = zf  # type: ignore[attr-defined]
            names = zf.namelist()
            name_set = set(names)
            if "META-INF/container.xml" not in name_set:
                raise ValueError("EPUB invalide : META-INF/container.xml est introuvable.")
            container_root = _parse_xml(zf.read("META-INF/container.xml"))
            rootfile_path: str | None = None
            for el in container_root.iter():
                if _local(el.tag) == "rootfile" and el.get("full-path"):
                    if (el.get("media-type") or "application/oebps-package+xml") == "application/oebps-package+xml":
                        rootfile_path = el.get("full-path")
                        break
            if rootfile_path is None:
                for el in container_root.iter():
                    if _local(el.tag) == "rootfile" and el.get("full-path"):
                        rootfile_path = el.get("full-path")
                        break
            if rootfile_path is None or rootfile_path not in name_set:
                raise ValueError("EPUB invalide : le manifeste OPF déclaré dans container.xml est introuvable.")
            opf_path = rootfile_path
            opf_data = zf.read(opf_path)
            try:
                opf_root = _parse_xml(opf_data)
            except etree.XMLSyntaxError as exc:
                raise ValueError(f"OPF XML invalide : {exc}") from exc

            manifest_items, spine_ids, ncx_hint = _parse_opf_structure(opf_root, name_set, opf_path)
            manifest_by_id = {item["id"]: item for item in manifest_items if item["id"]}

            # --- NCX ---
            ncx_item = next(
                (i for i in manifest_items if i["media_type"] == "application/x-dtbncx+xml" and i["zip_path"]),
                None,
            )
            if ncx_item is None and ncx_hint:
                hint_item = manifest_by_id.get(ncx_hint[0])
                if hint_item is not None and hint_item["zip_path"]:
                    ncx_item = hint_item
            ncx_path = ncx_item["zip_path"] if ncx_item else None
            toc_map: dict[str, str] = {}
            ncx_count = 0
            if ncx_path and ncx_path in name_set:
                ncx_data = zf.read(ncx_path)
                toc_map, _ = _ncx_labels(ncx_data, ncx_path, name_set)
                try:
                    ncx_root = _parse_xml(ncx_data)
                    for ordinal, text_el in enumerate(_ncx_text_elements(ncx_root)):
                        raw = text_el.text or ""
                        prefix, core, suffix = split_edge_whitespace(raw)
                        if not core:
                            continue
                        segment = ctx.add(
                            f"ncx:t{ordinal:05d}",
                            core,
                            locator={"kind": "ncx"},
                            label="Sommaire (NCX)",
                            chapter_title="Navigation",
                        )
                        if segment:
                            ncx_count += 1
                except etree.XMLSyntaxError:
                    warnings.append("NCX illisible : le sommaire n'a pas pu être traduit.")
            elif ncx_item is not None:
                warnings.append("NCX déclaré mais introuvable dans l'archive.")

            # --- Métadonnées OPF ---
            opf_count = 0
            for ordinal, meta_el in enumerate(_opf_meta_elements(opf_root)):
                raw = meta_el.text or ""
                prefix, core, suffix = split_edge_whitespace(raw)
                if not core:
                    continue
                segment = ctx.add(
                    f"opf:t{ordinal:05d}",
                    core,
                    locator={"kind": "opf_metadata", "tag": _local(meta_el.tag)},
                    label="Métadonnées du livre",
                    chapter_title="Métadonnées",
                )
                if segment:
                    opf_count += 1

            # --- Documents XHTML : spine puis annexes du manifeste ---
            spine_entries: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            for idref in spine_ids:
                item = manifest_by_id.get(idref)
                if item is None:
                    warnings.append(f"Entrée de spine introuvable dans le manifeste : {idref}.")
                    continue
                if idref in seen_ids:
                    continue
                seen_ids.add(idref)
                zip_path = item["zip_path"]
                if not zip_path:
                    warnings.append(f"Fichier introuvable pour l'élément de spine {idref} ({item['href']}).")
                    continue
                if item["media_type"] not in _HTML_MEDIA_TYPES and not zip_path.lower().endswith((".xhtml", ".html", ".htm")):
                    continue
                spine_entries.append(item)
            spine_paths = {item["zip_path"] for item in spine_entries}
            extra_entries = [
                item for item in manifest_items
                if item["zip_path"]
                and item["zip_path"] not in spine_paths
                and (item["media_type"] in _HTML_MEDIA_TYPES or item["zip_path"].lower().endswith((".xhtml", ".html", ".htm")))
            ]

            total_chapters = len(spine_entries)
            processed_paths: set[str] = set()
            for spine_idx, item in enumerate(spine_entries, 1):
                zip_path = item["zip_path"]
                if zip_path in processed_paths:
                    continue
                processed_paths.add(zip_path)
                data = zf.read(zip_path)
                mode = _choose_html_mode(data)
                label = toc_map.get(zip_path) or _fallback_label(data) or f"Chapitre {spine_idx}"
                doc = self._process_xhtml_doc(
                    ctx,
                    zip_path=zip_path,
                    mode=mode,
                    scope=f"doc{spine_idx:03d}",
                    chapter=spine_idx,
                    chapter_title=label,
                    label=label,
                )
                html_docs.append(doc)

            for extra_idx, item in enumerate(extra_entries, 1):
                zip_path = item["zip_path"]
                if zip_path in processed_paths:
                    continue
                processed_paths.add(zip_path)
                data = zf.read(zip_path)
                mode = _choose_html_mode(data)
                label = toc_map.get(zip_path) or _fallback_label(data) or f"Document annexe {extra_idx}"
                doc = self._process_xhtml_doc(
                    ctx,
                    zip_path=zip_path,
                    mode=mode,
                    scope=f"extra{extra_idx:03d}",
                    chapter=None,
                    chapter_title=label,
                    label=label,
                )
                html_docs.append(doc)

            image_entries = [
                n for n in name_set
                if not n.endswith("/") and posixpath.splitext(n.lower())[1] in _IMAGE_EXTS
            ]
            mimetype_ok = "mimetype" in name_set and zf.read("mimetype").strip() == EPUB_MIMETYPE

        if getattr(ctx, "_zf", None) is not None:
            delattr(ctx, "_zf")
        edited_parts: list[str] = []
        if opf_count:
            edited_parts.append(opf_path)
        if ncx_count and ncx_path:
            edited_parts.append(ncx_path)
        for doc in html_docs:
            if doc["count"] > 0:
                edited_parts.append(doc["zip_path"])
        edited_parts = list(dict.fromkeys(edited_parts))
        ctx.save_json(
            "epub_meta.json",
            {
                "opf_path": opf_path,
                "ncx_path": ncx_path,
                "opf_count": opf_count,
                "ncx_count": ncx_count,
                "html_docs": html_docs,
                "edited_parts": edited_parts,
                "segment_count": ctx.sink.count,
                "images_total": len(image_entries),
            },
        )
        if not mimetype_ok:
            warnings.append("Entrée mimetype absente ou non conforme : elle sera normalisée dans l'EPUB final.")
        if not total_chapters:
            warnings.append("Aucun chapitre XHTML trouvé dans le spine.")
        if ctx.sink.count == 0:
            warnings.append("Aucun texte traduisible détecté dans cet EPUB.")
        return ctx.build_result(
            summary=(
                f"EPUB · {total_chapters} chapitre(s) · {ctx.sink.count} bloc(s) de texte "
                f"· {len(image_entries)} image(s) protégée(s)"
            ),
            kind="epub",
            total_chapters=total_chapters or None,
            images_total=len(image_entries),
            assets_total=len(edited_parts),
            warnings=warnings,
        )

    # -- reconstruction -----------------------------------------------------

    def _rebuild_opus_metadata(self, data: bytes, ctx: RebuildContext, count: int) -> bytes:
        root = _parse_xml(data)
        used = 0
        for ordinal, meta_el in enumerate(_opf_meta_elements(root)):
            raw = meta_el.text or ""
            prefix, core, suffix = split_edge_whitespace(raw)
            if not core:
                continue
            translated = ctx.tr(f"opf:t{ordinal:05d}")
            meta_el.text = prefix + translated + suffix
            used += 1
        if used != count:
            raise DocumentIntegrityError("Les métadonnées OPF reconstruites diffèrent de l'extraction.")
        return _serialize_xml(root)

    def _rebuild_ncx(self, data: bytes, ctx: RebuildContext, count: int) -> bytes:
        root = _parse_xml(data)
        used = 0
        for ordinal, text_el in enumerate(_ncx_text_elements(root)):
            raw = text_el.text or ""
            prefix, core, suffix = split_edge_whitespace(raw)
            if not core:
                continue
            translated = ctx.tr(f"ncx:t{ordinal:05d}")
            text_el.text = prefix + translated + suffix
            used += 1
        if used != count:
            raise DocumentIntegrityError("Le sommaire NCX reconstruit diffère de l'extraction.")
        return _serialize_xml(root)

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
        meta = ctx.load_json("epub_meta.json")
        modified_parts: dict[str, bytes] = {}
        with zipfile.ZipFile(ctx.source_path, "r") as source_zip:
            source_names = set(source_zip.namelist())
            opf_path = meta["opf_path"]
            if meta["opf_count"] > 0:
                modified_parts[opf_path] = self._rebuild_opus_metadata(
                    source_zip.read(opf_path), ctx, meta["opf_count"]
                )
            ncx_path = meta.get("ncx_path")
            if meta["ncx_count"] > 0:
                if not ncx_path or ncx_path not in source_names:
                    raise DocumentIntegrityError("NCX introuvable pour la reconstruction.")
                modified_parts[ncx_path] = self._rebuild_ncx(
                    source_zip.read(ncx_path), ctx, meta["ncx_count"]
                )
            for doc in meta["html_docs"]:
                if doc["count"] == 0:
                    continue
                zip_path = doc["zip_path"]
                if zip_path not in source_names:
                    raise DocumentIntegrityError(f"Document XHTML introuvable : {zip_path}")
                data = source_zip.read(zip_path)
                if doc["mode"] == "xhtml":
                    rebuilt_bytes, used = rebuild_xhtml(data, ctx.tr, doc["scope"])
                else:
                    encoding = doc.get("encoding", "utf-8")
                    html = data.decode(encoding)
                    rebuilt_html, used = rebuild_html(html, ctx.tr, doc["scope"])
                    rebuilt_bytes = rebuilt_html.encode(encoding)
                if used != doc["count"]:
                    raise DocumentIntegrityError(
                        f"Le document {zip_path} reconstruit ne correspond pas au document extrait."
                    )
                modified_parts[zip_path] = rebuilt_bytes

            expected_edited = set(meta["edited_parts"])
            if set(modified_parts) != expected_edited:
                raise DocumentIntegrityError(
                    "La liste des parties EPUB reconstruites ne correspond pas à l'extraction."
                )

            ctx.output_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = ctx.output_path.with_suffix(ctx.output_path.suffix + ".tmp")
            infos = source_zip.infolist()
            with zipfile.ZipFile(tmp_path, "w") as out_zip:
                # 1. mimetype en premier, stocké sans compression.
                mt_info = zipfile.ZipInfo("mimetype", date_time=(1980, 1, 1, 0, 0, 0))
                mt_info.compress_type = zipfile.ZIP_STORED
                out_zip.writestr(mt_info, EPUB_MIMETYPE)
                # 2. Toutes les autres entrées dans l'ordre d'origine.
                for info in infos:
                    if info.filename == "mimetype":
                        continue
                    new_info = self._zip_info(info)
                    if info.filename in modified_parts:
                        out_zip.writestr(new_info, modified_parts[info.filename])
                    else:
                        with source_zip.open(info, "r") as src, out_zip.open(new_info, "w") as dst:
                            shutil.copyfileobj(src, dst, length=1024 * 1024)

            # 3. Vérification d'intégrité de l'EPUB produit.
            assets_total = 0
            assets_unchanged = 0
            images_total = 0
            images_unchanged = 0
            with zipfile.ZipFile(tmp_path, "r") as out_zip:
                if out_zip.testzip() is not None:
                    raise DocumentIntegrityError("L'archive EPUB reconstruite est corrompue.")
                first = out_zip.infolist()[0]
                if first.filename != "mimetype" or first.compress_type != zipfile.ZIP_STORED:
                    raise DocumentIntegrityError("L'entrée mimetype EPUB n'est pas conforme.")
                if out_zip.read("mimetype") != EPUB_MIMETYPE:
                    raise DocumentIntegrityError("Le mimetype EPUB reconstruit est invalide.")
                out_names = set(out_zip.namelist())
                if "META-INF/container.xml" not in out_names:
                    raise DocumentIntegrityError("container.xml absent de l'EPUB reconstruit.")
                for info in infos:
                    if info.filename in modified_parts or info.filename == "mimetype":
                        continue
                    assets_total += 1
                    is_image = (
                        not info.filename.endswith("/")
                        and posixpath.splitext(info.filename.lower())[1] in _IMAGE_EXTS
                    )
                    if is_image:
                        images_total += 1
                    if info.filename in out_names and out_zip.read(info.filename) == source_zip.read(info):
                        assets_unchanged += 1
                        if is_image:
                            images_unchanged += 1
            if assets_unchanged != assets_total or images_unchanged != images_total:
                tmp_path.unlink(missing_ok=True)
                raise DocumentIntegrityError(
                    "Intégrité EPUB compromise : une ressource (image, CSS, police…) a été altérée."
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
