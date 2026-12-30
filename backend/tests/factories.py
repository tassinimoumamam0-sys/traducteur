"""Fabriques de documents de test minimaux mais réalistes."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

PNG_BYTES_CACHE: dict[tuple[int, ...], bytes] = {}


def make_png_bytes(color: tuple[int, int, int] = (196, 48, 36), size: tuple[int, int] = (48, 32)) -> bytes:
    key = (*color, *size)
    if key in PNG_BYTES_CACHE:
        return PNG_BYTES_CACHE[key]
    image = Image.new("RGB", size, color)
    for x in range(0, size[0], 4):
        image.putpixel((x, 0), (250, 240, 220))
        image.putpixel((x, size[1] - 1), (30, 30, 40))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    data = buffer.getvalue()
    PNG_BYTES_CACHE[key] = data
    return data


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------


def make_docx(path: Path, image_bytes: bytes | None = None) -> Path:
    from docx import Document
    from docx.shared import Inches

    doc = Document()
    doc.add_heading("The Old Book", level=1)
    paragraph = doc.add_paragraph()
    paragraph.add_run("Hello ")
    bold = paragraph.add_run("bright")
    bold.bold = True
    paragraph.add_run(" world, this is a faithful document.")

    italic_para = doc.add_paragraph()
    italic_para.add_run("A ")
    italic_run = italic_para.add_run("simple")
    italic_run.italic = True
    italic_para.add_run(" line with many words to check the distribution.")

    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "First cell text"
    table.cell(0, 1).text = "Second cell text"

    if image_bytes:
        doc.add_picture(io.BytesIO(image_bytes), width=Inches(1.0))

    section = doc.sections[0]
    section.header.paragraphs[0].text = "Header note"
    section.footer.paragraphs[0].text = "Footer note"
    doc.core_properties.title = "The Old Book"
    doc.save(str(path))
    return path


# ---------------------------------------------------------------------------
# ODT
# ---------------------------------------------------------------------------

_ODT_CONTENT = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
    xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
    xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
    xmlns:xlink="http://www.w3.org/1999/xlink">
  <office:body>
    <office:text>
      <text:h text:outline-level="1">The Old Book</text:h>
      <text:p>Hello <text:span text:style-name="Strong_20_Emphasis">bright</text:span> world, this is a faithful document.</text:p>
      <text:p>Paragraph with a <text:a xlink:href="https://example.com/page">link label</text:a> and a note.</text:p>
      <table:table table:name="Table1">
        <table:table-row>
          <table:table-cell><text:p>First cell text</text:p></table:table-cell>
          <table:table-cell><text:p>Second cell text</text:p></table:table-cell>
        </table:table-row>
      </table:table>
      <text:p><draw:frame draw:name="Image1"><draw:image xlink:href="Pictures/logo.png"/></draw:frame></text:p>
    </office:text>
  </office:body>
</office:document-content>
"""

_ODT_STYLES = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles
    xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0">
  <office:master-styles>
    <style:master-page style:name="Standard">
      <style:header><text:p>Header note</text:p></style:header>
      <style:footer><text:p>Footer note</text:p></style:footer>
    </style:master-page>
  </office:master-styles>
</office:document-styles>
"""

_ODT_MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">
  <manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>
  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="Pictures/logo.png" manifest:media-type="image/png"/>
</manifest:manifest>
"""


def make_odt(path: Path, image_bytes: bytes | None = None, thumbnail_bytes: bytes | None = None) -> Path:
    image_bytes = image_bytes or make_png_bytes((30, 110, 160))
    thumbnail_bytes = thumbnail_bytes or make_png_bytes((240, 220, 180), (24, 24))
    with zipfile.ZipFile(path, "w") as zf:
        mt = zipfile.ZipInfo("mimetype", date_time=(2024, 1, 1, 0, 0, 0))
        mt.compress_type = zipfile.ZIP_STORED
        zf.writestr(mt, "application/vnd.oasis.opendocument.text")
        zf.writestr("content.xml", _ODT_CONTENT, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("styles.xml", _ODT_STYLES, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("META-INF/manifest.xml", _ODT_MANIFEST, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("Pictures/logo.png", image_bytes, compress_type=zipfile.ZIP_STORED)
        zf.writestr("Thumbnails/thumbnail.png", thumbnail_bytes, compress_type=zipfile.ZIP_DEFLATED)
    return path


# ---------------------------------------------------------------------------
# EPUB
# ---------------------------------------------------------------------------

_EPUB_CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

_EPUB_OPF = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:title>The Old Book</dc:title>
    <dc:creator>Jane Writer</dc:creator>
    <dc:description>A faithful story about brave people.</dc:description>
    <dc:subject>Fiction</dc:subject>
    <dc:language>en</dc:language>
    <dc:identifier id="bookid">urn:uuid:12345678-1234-1234-1234-1234567890ab</dc:identifier>
  </metadata>
  <manifest>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="css" href="styles/main.css" media-type="text/css"/>
    <item id="cover" href="images/cover.png" media-type="image/png"/>
    <item id="ch1" href="text/chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="text/chapter2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine toc="ncx">
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
  </spine>
</package>
"""

_EPUB_NCX = """<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head><meta name="dtb:uid" content="urn:uuid:12345678-1234-1234-1234-1234567890ab"/></head>
  <docTitle><text>The Old Book</text></docTitle>
  <navMap>
    <navPoint id="nav1" playOrder="1">
      <navLabel><text>First Chapter</text></navLabel>
      <content src="text/chapter1.xhtml"/>
    </navPoint>
    <navPoint id="nav2" playOrder="2">
      <navLabel><text>Second Chapter</text></navLabel>
      <content src="text/chapter2.xhtml"/>
    </navPoint>
  </navMap>
</ncx>
"""

_EPUB_CH1 = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">
<head>
  <title>First Chapter</title>
  <link rel="stylesheet" type="text/css" href="../styles/main.css"/>
</head>
<body>
  <h1 id="c1">First Chapter</h1>
  <p>Hello <em>bright</em> world. This is the first chapter of a faithful book.</p>
  <p><img src="../images/cover.png" alt="A red cover"/></p>
</body>
</html>
"""

_EPUB_CH2 = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">
<head>
  <title>Second Chapter</title>
</head>
<body>
  <h1 id="c2">Second Chapter</h1>
  <p>“Second chapter — with typographic quotes,” she said.</p>
  <p>The end of the story.</p>
</body>
</html>
"""

_EPUB_CSS = """/* Ne pas traduire : commentaire CSS */
body { font-family: serif; line-height: 1.5; }
p { text-indent: 1.5em; }
"""


def make_epub(path: Path, image_bytes: bytes | None = None) -> Path:
    image_bytes = image_bytes or make_png_bytes((150, 40, 80), (60, 90))
    with zipfile.ZipFile(path, "w") as zf:
        mt = zipfile.ZipInfo("mimetype", date_time=(2024, 1, 1, 0, 0, 0))
        mt.compress_type = zipfile.ZIP_STORED
        zf.writestr(mt, "application/epub+zip")
        zf.writestr("META-INF/container.xml", _EPUB_CONTAINER, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", _EPUB_OPF, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", _EPUB_NCX, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/styles/main.css", _EPUB_CSS, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/images/cover.png", image_bytes, compress_type=zipfile.ZIP_STORED)
        zf.writestr("OEBPS/text/chapter1.xhtml", _EPUB_CH1, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/text/chapter2.xhtml", _EPUB_CH2, compress_type=zipfile.ZIP_DEFLATED)
    return path


# ---------------------------------------------------------------------------
# RTF
# ---------------------------------------------------------------------------

RTF_SAMPLE = (
    r"{\rtf1\ansi\ansicpg1252\deff0"
    "\n"
    r"{\fonttbl{\f0\fnil\fcharset0 Liberation Serif;}}"
    "\n"
    r"{\colortbl;\red255\green0\blue0;}"
    "\n"
    r"{\*\generator TestGen 1.0;}"
    "\n"
    r"{\pict\pngblip\picw10\pich10 89504e470d0a1a0a0000000d49484452}"
    "\n"
    r"\pard\f0\fs24 Hello \'e9 world.\par"
    "\n"
    r"\pard This is \b bright\b0  and \u339?il text.\par"
    "\n"
    r"Caf\'e9 cr\'e8me\par"
    "\n"
    "}\n"
)


def make_rtf(path: Path) -> Path:
    path.write_bytes(RTF_SAMPLE.encode("latin-1"))
    return path


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def make_pdf(path: Path, image_bytes: bytes | None = None) -> Path:
    import pymupdf as fitz

    image_bytes = image_bytes or make_png_bytes((60, 120, 70), (80, 60))
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 90), "The Old Book", fontsize=24, fontname="helv", color=(0, 0, 0))
    page.insert_textbox(
        fitz.Rect(72, 120, 523, 230),
        "Hello world. This is a faithful document with a small paragraph of text "
        "that will be translated into French without losing any sentence.",
        fontsize=11,
        fontname="helv",
    )
    page.insert_text((72, 260), "A second block on the same page.", fontsize=11, fontname="tiro")
    page.insert_image(fitz.Rect(72, 500, 232, 620), stream=image_bytes)
    page2 = doc.new_page(width=595, height=842)
    page2.insert_text((72, 90), "Second page: the end of the story.", fontsize=14, fontname="tiro")
    doc.set_metadata({"title": "The Old Book", "author": "Jane Writer", "subject": "Tests"})
    doc.save(str(path))
    doc.close()
    return path


def make_scanned_pdf(path: Path) -> Path:
    """PDF d'une page « scannée » : uniquement une image pleine page, aucun texte."""
    import pymupdf as fitz

    image = Image.new("RGB", (600, 800), (252, 250, 245))
    for y in range(60, 120, 6):
        for x in range(60, 540, 3):
            image.putpixel((x, y), (40, 40, 50))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_image(page.rect, stream=buffer.getvalue())
    doc.save(str(path))
    doc.close()
    return path
