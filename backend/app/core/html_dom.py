"""Extraction et réinjection de texte dans les documents HTML et XHTML.

Deux modes stricts et déterministes :
- `html`  : BeautifulSoup (html.parser), qui préserve la structure et le doctype ;
- `xhtml` : lxml.etree en XML strict, qui préserve les espaces de noms EPUB.

Seuls les nœuds texte visibles et quelques attributs porteurs de texte (alt,
title, aria-label, placeholder, value de bouton) sont traduits. Les balises
script/style/svg/math, les commentaires, les chemins d'images et les autres
attributs ne sont jamais modifiés.
"""

from __future__ import annotations

from typing import Callable

from bs4 import BeautifulSoup, NavigableString, Tag
from lxml import etree

SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "math"}
TRANSLATABLE_ATTRS = ("alt", "title", "aria-label", "placeholder")

AddFn = Callable[[str, str], None]
GetFn = Callable[[str], str]


def split_edge_whitespace(text: str) -> tuple[str, str, str]:
    stripped_left = text.lstrip()
    prefix = text[: len(text) - len(stripped_left)]
    core = stripped_left.rstrip()
    suffix = stripped_left[len(core) :]
    return prefix, core, suffix


# ---------------------------------------------------------------------------
# Mode HTML (BeautifulSoup)
# ---------------------------------------------------------------------------


def _bs4_skip(node: Tag, tag_name: str | None = None) -> bool:
    name = tag_name if tag_name is not None else (node.name or "")
    if name.lower() in SKIP_TAGS:
        return True
    for parent in node.parents:
        if isinstance(parent, Tag) and (parent.name or "").lower() in SKIP_TAGS:
            return True
    return False


def _bs4_text_nodes(soup: BeautifulSoup) -> list[NavigableString]:
    nodes: list[NavigableString] = []
    for node in soup.descendants:
        if type(node) is NavigableString:
            parent = node.parent
            if isinstance(parent, Tag) and not _bs4_skip(parent):
                nodes.append(node)
    return nodes


def _is_button_value(tag: Tag) -> bool:
    if (tag.name or "").lower() != "input":
        return False
    return str(tag.get("type", "")).lower() in {"submit", "button", "reset"}


def _bs4_attr_targets(soup: BeautifulSoup) -> list[tuple[Tag, str]]:
    targets: list[tuple[Tag, str]] = []
    for tag in soup.find_all(True):
        if _bs4_skip(tag):
            continue
        for attr in TRANSLATABLE_ATTRS:
            value = tag.get(attr)
            if isinstance(value, str):
                targets.append((tag, attr))
        if _is_button_value(tag) and isinstance(tag.get("value"), str):
            targets.append((tag, "value"))
    return targets


def extract_html(html: str, add: AddFn, scope: str) -> int:
    soup = BeautifulSoup(html, "html.parser")
    text_counter = 0
    for node in _bs4_text_nodes(soup):
        _, core, _ = split_edge_whitespace(str(node))
        if not core:
            continue
        add(f"{scope}:t{text_counter:06d}", core)
        text_counter += 1
    attr_counter = 0
    for tag, attr in _bs4_attr_targets(soup):
        _, core, _ = split_edge_whitespace(str(tag.get(attr, "")))
        if not core:
            continue
        add(f"{scope}:a{attr_counter:06d}", core)
        attr_counter += 1
    return text_counter + attr_counter


def rebuild_html(html: str, get: GetFn, scope: str) -> tuple[str, int]:
    soup = BeautifulSoup(html, "html.parser")
    used = 0
    text_counter = 0
    for node in _bs4_text_nodes(soup):
        raw = str(node)
        prefix, core, suffix = split_edge_whitespace(raw)
        if not core:
            continue
        translated = get(f"{scope}:t{text_counter:06d}")
        text_counter += 1
        node.replace_with(prefix + translated + suffix)
        used += 1
    attr_counter = 0
    for tag, attr in _bs4_attr_targets(soup):
        raw = str(tag.get(attr, ""))
        prefix, core, suffix = split_edge_whitespace(raw)
        if not core:
            continue
        translated = get(f"{scope}:a{attr_counter:06d}")
        attr_counter += 1
        tag[attr] = prefix + translated + suffix
        used += 1
    return str(soup), used


# ---------------------------------------------------------------------------
# Mode XHTML (lxml XML strict)
# ---------------------------------------------------------------------------


def _local(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        tag = tag.rsplit("}", 1)[1]
    if ":" in tag:
        tag = tag.rsplit(":", 1)[1]
    return tag.lower()


def parse_xhtml(data: bytes) -> etree._ElementTree:
    parser = etree.XMLParser(
        recover=False,
        resolve_entities=False,
        no_network=True,
        huge_tree=True,
        remove_blank_text=False,
        load_dtd=False,
    )
    return etree.parse(_BytesReader(data), parser)


class _BytesReader:
    """Petit adaptateur évitant un import io inutile dans les signatures."""

    def __init__(self, data: bytes):
        import io

        self._io = io.BytesIO(data)

    def read(self, *args, **kwargs):  # pragma: no cover - délégation
        return self._io.read(*args, **kwargs)


def _xhtml_skipped_ancestors(el: etree._Element) -> bool:
    current: etree._Element | None = el
    while current is not None:
        if _local(current.tag) in SKIP_TAGS:
            return True
        current = current.getparent()
    return False


def _xhtml_text_slots(root: etree._Element) -> list[tuple[etree._Element, str]]:
    slots: list[tuple[etree._Element, str]] = []

    def walk(el: etree._Element, ancestor_skipped: bool) -> None:
        skipped = ancestor_skipped or _local(el.tag) in SKIP_TAGS
        if not skipped and el.text and el.text.strip():
            slots.append((el, "text"))
        for child in el:
            if isinstance(child.tag, str):
                walk(child, skipped)
            # Le tail appartient au parent : il reste visible même si l'enfant
            # est un commentaire ou une balise ignorée (script, etc.).
            if not skipped and child.tail and child.tail.strip():
                slots.append((child, "tail"))

    walk(root, False)
    return slots


def _xhtml_attr_targets(root: etree._Element) -> list[tuple[etree._Element, str]]:
    targets: list[tuple[etree._Element, str]] = []
    for el in root.iter():
        if not isinstance(el.tag, str) or _xhtml_skipped_ancestors(el):
            continue
        for attr in TRANSLATABLE_ATTRS:
            if isinstance(el.attrib.get(attr), str):
                targets.append((el, attr))
        if _local(el.tag) == "input" and str(el.attrib.get("type", "")).lower() in {
            "submit",
            "button",
            "reset",
        } and isinstance(el.attrib.get("value"), str):
            targets.append((el, "value"))
    return targets


def extract_xhtml(data: bytes | str, add: AddFn, scope: str) -> int:
    if isinstance(data, str):
        data = data.encode("utf-8")
    tree = parse_xhtml(data)
    root = tree.getroot()
    text_counter = 0
    for el, slot in _xhtml_text_slots(root):
        raw = el.text if slot == "text" else el.tail
        _, core, _ = split_edge_whitespace(raw or "")
        if not core:
            continue
        add(f"{scope}:t{text_counter:06d}", core)
        text_counter += 1
    attr_counter = 0
    for el, attr in _xhtml_attr_targets(root):
        _, core, _ = split_edge_whitespace(str(el.attrib.get(attr, "")))
        if not core:
            continue
        add(f"{scope}:a{attr_counter:06d}", core)
        attr_counter += 1
    return text_counter + attr_counter


def serialize_xhtml(tree: etree._ElementTree, original: bytes | None = None) -> bytes:
    doctype = tree.docinfo.doctype or None
    body = etree.tostring(tree.getroot(), encoding="utf-8", xml_declaration=False)
    declaration = b'<?xml version="1.0" encoding="utf-8"?>\n'
    if original:
        head = original.lstrip()[:120].lower()
        if b"standalone" in head and b"yes" in head:
            declaration = b'<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n'
    if doctype:
        return declaration + doctype.encode("utf-8") + b"\n" + body
    return declaration + body


def rebuild_xhtml(data: bytes | str, get: GetFn, scope: str) -> tuple[bytes, int]:
    if isinstance(data, str):
        data = data.encode("utf-8")
    tree = parse_xhtml(data)
    root = tree.getroot()
    used = 0
    text_counter = 0
    for el, slot in _xhtml_text_slots(root):
        raw = el.text if slot == "text" else el.tail
        prefix, core, suffix = split_edge_whitespace(raw or "")
        if not core:
            continue
        translated = get(f"{scope}:t{text_counter:06d}")
        text_counter += 1
        if slot == "text":
            el.text = prefix + translated + suffix
        else:
            el.tail = prefix + translated + suffix
        used += 1
    attr_counter = 0
    for el, attr in _xhtml_attr_targets(root):
        raw = str(el.attrib.get(attr, ""))
        prefix, core, suffix = split_edge_whitespace(raw)
        if not core:
            continue
        translated = get(f"{scope}:a{attr_counter:06d}")
        attr_counter += 1
        el.attrib[attr] = prefix + translated + suffix
        used += 1
    return serialize_xhtml(tree, original=data), used
