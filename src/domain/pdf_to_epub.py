"""Reglas puras de PDF a EPUB: saneamiento, capítulos y documentos XML del libro (EPUB 3).

No toca archivos ni motores. El adaptador de ``infrastructure`` obtiene el Markdown del PDF, lo
divide con ``split_markdown_into_chapters``, lo convierte a XHTML y empaqueta lo que construyen
las funciones ``build_*`` de aquí. Todo texto que entra en un documento XML se escapa.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final
from xml.sax.saxutils import escape

from domain.epub_to_pdf import clean_metadata_text

EPUB_MIMETYPE: Final = "application/epub+zip"
DEFAULT_LANGUAGE: Final = "es"
MAX_TEXT_CHARS: Final = 200
MAX_LANGUAGE_CHARS: Final = 35

CONTENT_OPF_PATH: Final = "OEBPS/content.opf"
NAV_PATH: Final = "OEBPS/nav.xhtml"
CSS_PATH: Final = "OEBPS/style.css"
CONTAINER_PATH: Final = "META-INF/container.xml"
CHAPTER_DIR: Final = "OEBPS"

EPUB_CSS: Final = """\
body { font-family: serif; line-height: 1.5; margin: 0 4%; }
h1, h2, h3, h4, h5, h6 { font-family: sans-serif; line-height: 1.25; margin: 1.2em 0 0.5em; }
h1 { font-size: 1.7em; }
h2 { font-size: 1.4em; }
h3 { font-size: 1.2em; }
h4, h5, h6 { font-size: 1.05em; }
p { margin: 0 0 0.8em; }
ul, ol { margin: 0 0 0.8em; }
blockquote { margin: 0.8em 0 0.8em 1em; padding-left: 0.8em; border-left: 3px solid #b8c0cc; }
code { font-family: monospace; font-size: 0.92em; }
pre { font-family: monospace; font-size: 0.88em; white-space: pre-wrap; margin: 0.8em 0; padding: 0.5em; border: 1px solid #d0d5dc; }
pre code { font-size: 1em; }
table { border-collapse: collapse; margin: 0.8em 0; }
th, td { border: 1px solid #8c959f; padding: 0.3em 0.5em; text-align: left; vertical-align: top; }
th { font-weight: bold; }
hr { border: 0; border-top: 1px solid #b8c0cc; margin: 1.5em 0; }
a { color: #0b5cad; }
"""

# Caracteres que XML 1.0 no admite (ni siquiera escapados): controles salvo tab, salto de línea y
# retorno, sustitutos y los dos no-caracteres U+FFFE y U+FFFF.
_XML_ILLEGAL: Final = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_LANGUAGE_PRIMARY: Final = re.compile(r"^[A-Za-z]{2,3}$")
_LANGUAGE_SCRIPT: Final = re.compile(r"^[A-Za-z]{4}$")
_LANGUAGE_REGION: Final = re.compile(r"^(?:[A-Za-z]{2}|[0-9]{3})$")
_LANGUAGE_VARIANT: Final = re.compile(r"^(?:[A-Za-z0-9]{5,8}|[0-9][A-Za-z0-9]{3})$")
_FENCE_OPEN: Final = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_HEADING: Final = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_HEADING_CLOSING: Final = re.compile(r"(?:^|[ \t]+)#+[ \t]*$")
_MD_LINK: Final = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MD_ESCAPE: Final = re.compile(r"\\([!-/:-@\[-`{-~])")
_MD_EMPHASIS: Final = re.compile(r"[*`]+|~~|(?<!\w)_+|_+(?!\w)")


@dataclass(frozen=True)
class PdfToEpubOptions:
    """``title`` y ``author`` en ``None`` se toman del PDF.

    ``fallback_title`` es el título cuando ni las opciones ni el PDF traen uno: el caso de uso
    pone ahí el nombre del PDF original (el archivo que se lee puede ser un temporal de OCR).
    """

    title: str | None = None
    author: str | None = None
    language: str = DEFAULT_LANGUAGE
    split_chapters: bool = True
    fallback_title: str | None = None


@dataclass(frozen=True)
class EpubChapter:
    filename: str
    title: str
    markdown: str


def strip_xml_illegal_chars(value: str) -> str:
    """Quita lo que no puede aparecer en un documento XML 1.0."""
    return _XML_ILLEGAL.sub("", value)


def sanitize_epub_text(value: str | None, fallback: str, max_len: int = MAX_TEXT_CHARS) -> str:
    """Texto de título o autor: sin caracteres de control, con espacios simples y de ``max_len``
    caracteres como máximo. Si queda vacío se usa ``fallback`` (limpiado igual)."""
    cleaned = clean_metadata_text(strip_xml_illegal_chars(value or ""), max_len)
    if cleaned:
        return cleaned
    return clean_metadata_text(strip_xml_illegal_chars(fallback), max_len)


def sanitize_epub_language(value: str | None) -> str:
    """Código de idioma BCP-47 sencillo (``es``, ``en``, ``es-ES``, ``zh-Hans-CN``) con su
    mayúscula habitual; ``"es"`` si ``value`` no es válido. Acepta ``_`` como separador."""
    if not value:
        return DEFAULT_LANGUAGE
    text = value.strip().replace("_", "-")
    if not text or len(text) > MAX_LANGUAGE_CHARS:
        return DEFAULT_LANGUAGE
    parts = text.split("-")
    if not _LANGUAGE_PRIMARY.match(parts[0]):
        return DEFAULT_LANGUAGE
    result = [parts[0].lower()]
    for part in parts[1:]:
        if _LANGUAGE_SCRIPT.match(part) and len(result) == 1:
            result.append(part.title())
        elif _LANGUAGE_REGION.match(part) and not any(_is_region(item) for item in result[1:]):
            result.append(part.upper())
        elif _LANGUAGE_VARIANT.match(part):
            result.append(part.lower())
        else:
            return DEFAULT_LANGUAGE
    return "-".join(result)


def _is_region(subtag: str) -> bool:
    return bool(_LANGUAGE_REGION.match(subtag))


# --- Capítulos --------------------------------------------------------------------------------


def split_markdown_into_chapters(
    markdown: str, *, default_title: str, split_chapters: bool = True
) -> tuple[EpubChapter, ...]:
    """Divide el Markdown en capítulos ``ch001.xhtml``, ``ch002.xhtml``…

    Con ``split_chapters`` se corta en cada encabezado de nivel 1 (``# ``) o, si no hay
    ninguno, de nivel 2 (``## ``). Los ``#`` dentro de bloques de código con cercas (```` ``` ``
    o ``~~~``) no cuentan. El texto anterior al primer encabezado forma un capítulo inicial con
    ``default_title``. Sin encabezados, o sin ``split_chapters``, hay un único capítulo.
    """
    text = strip_xml_illegal_chars(markdown).replace("\r\n", "\n").replace("\r", "\n")
    fallback = sanitize_epub_text(default_title, "Documento")
    lines = text.split("\n")
    headings = _find_headings(lines)
    level = next((lv for lv in (1, 2) if any(h[1] == lv for h in headings)), 0)
    if not split_chapters or level == 0:
        return (_chapter(1, fallback, lines),)
    starts = [(index, title) for index, found_level, title in headings if found_level == level]
    chapters: list[EpubChapter] = []
    first = starts[0][0]
    if any(line.strip() for line in lines[:first]):
        chapters.append(_chapter(1, fallback, lines[:first]))
    for position, (start, raw_title) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        title = sanitize_epub_text(_plain_heading_text(raw_title), fallback)
        chapters.append(_chapter(len(chapters) + 1, title, lines[start:end]))
    return tuple(chapters)


def _chapter(number: int, title: str, lines: Sequence[str]) -> EpubChapter:
    body = "\n".join(lines).strip("\n")
    return EpubChapter(f"ch{number:03d}.xhtml", title, f"{body}\n" if body else "")


def _find_headings(lines: Sequence[str]) -> list[tuple[int, int, str]]:
    """``(línea, nivel, texto)`` de cada encabezado ATX fuera de los bloques de código."""
    found: list[tuple[int, int, str]] = []
    fence: str | None = None
    for index, line in enumerate(lines):
        opening = _FENCE_OPEN.match(line)
        if fence is not None:
            if opening is not None and _closes_fence(opening, fence):
                fence = None
            continue
        if opening is not None and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
            fence = opening.group(1)
            continue
        match = _HEADING.match(line)
        if match is not None:
            found.append((index, len(match.group(1)), _HEADING_CLOSING.sub("", match.group(2) or "")))
    return found


def _closes_fence(match: re.Match[str], fence: str) -> bool:
    marks = match.group(1)
    return marks[0] == fence[0] and len(marks) >= len(fence) and not match.group(2).strip()


def _plain_heading_text(text: str) -> str:
    """Texto visible de un encabezado Markdown (sin enlaces, escapes ni énfasis)."""
    without_links = _MD_LINK.sub(r"\1", text)
    return _MD_EMPHASIS.sub("", _MD_ESCAPE.sub(r"\1", without_links))


# --- Documentos XML --------------------------------------------------------------------------


def _text(value: str) -> str:
    return escape(strip_xml_illegal_chars(value))


def _attr(value: str) -> str:
    return escape(strip_xml_illegal_chars(value), {'"': "&quot;"})


def build_container_xml() -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        f'    <rootfile full-path="{CONTENT_OPF_PATH}" '
        'media-type="application/oebps-package+xml"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    )


def build_content_opf(
    identifier: str,
    title: str,
    language: str,
    modified_iso: str,
    chapters: Sequence[EpubChapter],
    author: str | None = None,
) -> str:
    """Paquete EPUB 3.0: ``nav.xhtml`` (con ``properties="nav"``), ``style.css`` y cada capítulo
    en el ``manifest`` y en el ``spine``. ``modified_iso`` va como ``AAAA-MM-DDThh:mm:ssZ``."""
    items = "".join(
        f'    <item id="ch{n:03d}" href="{_attr(chapter.filename)}" '
        'media-type="application/xhtml+xml"/>\n'
        for n, chapter in enumerate(chapters, start=1)
    )
    spine = "".join(f'    <itemref idref="ch{n:03d}"/>\n' for n in range(1, len(chapters) + 1))
    creator = f"    <dc:creator>{_text(author)}</dc:creator>\n" if author else ""
    lang = _attr(language)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
        f'unique-identifier="book-id" xml:lang="{lang}">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="book-id">{_text(identifier)}</dc:identifier>\n'
        f"    <dc:title>{_text(title)}</dc:title>\n"
        f"    <dc:language>{_text(language)}</dc:language>\n"
        f"{creator}"
        f'    <meta property="dcterms:modified">{_text(modified_iso)}</meta>\n'
        "  </metadata>\n"
        "  <manifest>\n"
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
        'properties="nav"/>\n'
        '    <item id="css" href="style.css" media-type="text/css"/>\n'
        f"{items}"
        "  </manifest>\n"
        "  <spine>\n"
        f"{spine}"
        "  </spine>\n"
        "</package>\n"
    )


def build_nav_xhtml(title: str, language: str, chapters: Sequence[EpubChapter]) -> str:
    """Índice del libro (``<nav epub:type="toc">``) con un enlace por capítulo."""
    entries = "".join(
        f'      <li><a href="{_attr(chapter.filename)}">{_text(chapter.title)}</a></li>\n'
        for chapter in chapters
    )
    lang = _attr(language)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}" xml:lang="{lang}">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{_text(title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="style.css"/>\n'
        "</head>\n"
        "<body>\n"
        '  <nav epub:type="toc" id="toc">\n'
        f"    <h1>{_text(title)}</h1>\n"
        "    <ol>\n"
        f"{entries}"
        "    </ol>\n"
        "  </nav>\n"
        "</body>\n"
        "</html>\n"
    )


def build_chapter_xhtml(title: str, language: str, body_xhtml: str) -> str:
    """Documento XHTML de un capítulo. ``body_xhtml`` ya es XHTML bien formado (lo genera el
    adaptador con el HTML crudo desactivado); el título se escapa aquí."""
    lang = _attr(language)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}" xml:lang="{lang}">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{_text(title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="style.css"/>\n'
        "</head>\n"
        "<body>\n"
        f"{strip_xml_illegal_chars(body_xhtml)}"
        "</body>\n"
        "</html>\n"
    )
