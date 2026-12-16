"""PDF a EPUB: saneamiento, partición en capítulos y documentos XML del libro (puro)."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from domain.pdf_to_epub import (
    CHAPTER_DIR,
    CONTENT_OPF_PATH,
    EPUB_CSS,
    EPUB_MIMETYPE,
    EpubChapter,
    PdfToEpubOptions,
    build_chapter_xhtml,
    build_container_xml,
    build_content_opf,
    build_nav_xhtml,
    sanitize_epub_language,
    sanitize_epub_text,
    split_markdown_into_chapters,
    strip_xml_illegal_chars,
)

XHTML = "{http://www.w3.org/1999/xhtml}"
OPF = "{http://www.idpf.org/2007/opf}"
DC = "{http://purl.org/dc/elements/1.1/}"
EPUB_NS = "{http://www.idpf.org/2007/ops}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
HOSTILE = '<script>alert("x")</script> & "comillas" <b>'


def parse(document: str) -> ET.Element:
    return ET.fromstring(document.encode("utf-8"))


def split(markdown: str, **kwargs: bool) -> tuple[EpubChapter, ...]:
    return split_markdown_into_chapters(markdown, default_title="Mi libro", **kwargs)


def titles(chapters: tuple[EpubChapter, ...]) -> list[str]:
    return [chapter.title for chapter in chapters]


# --- Opciones -----------------------------------------------------------------------------------


def test_default_options_are_immutable() -> None:
    options = PdfToEpubOptions()
    assert options.title is None and options.author is None
    assert options.language == "es" and options.split_chapters is True
    assert options.fallback_title is None
    with pytest.raises(AttributeError):
        options.title = "otro"  # type: ignore[misc]


def test_constants() -> None:
    assert EPUB_MIMETYPE == "application/epub+zip"
    assert CONTENT_OPF_PATH == "OEBPS/content.opf" and CHAPTER_DIR == "OEBPS"
    assert "pre-wrap" in EPUB_CSS and "border" in EPUB_CSS


# --- Saneamiento -------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "   ", "\n\t", "\x00\x01\x02", "\ufffe\uffff"])
def test_empty_or_unusable_text_uses_the_fallback(value: str | None) -> None:
    assert sanitize_epub_text(value, "Respaldo") == "Respaldo"


def test_text_is_cleaned_and_normalized() -> None:
    assert sanitize_epub_text("  Cien\n años\tde\x00 soledad\x1f  ", "x") == "Cien años de soledad"
    assert sanitize_epub_text("Ñandú ¿qué? áéíóú", "x") == "Ñandú ¿qué? áéíóú"


def test_text_limits_length_and_cleans_the_fallback_too() -> None:
    assert len(sanitize_epub_text("ñ" * 500, "x")) == 200
    assert sanitize_epub_text("ñ" * 50, "x", max_len=10) == "ñ" * 10
    assert sanitize_epub_text(None, "  Mi\x00  libro ") == "Mi libro"


def test_xml_special_characters_survive_sanitizing_and_are_escaped_only_when_written() -> None:
    cleaned = sanitize_epub_text(HOSTILE, "x")
    assert cleaned == HOSTILE  # el saneamiento no deforma el texto
    chapter = EpubChapter("ch001.xhtml", cleaned, "")
    opf = parse(build_content_opf("id", cleaned, "es", "2026-01-01T00:00:00Z", [chapter], cleaned))
    assert opf.find(f"{OPF}metadata/{DC}title") is not None
    assert opf.findtext(f"{OPF}metadata/{DC}title") == HOSTILE
    assert opf.findtext(f"{OPF}metadata/{DC}creator") == HOSTILE


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("es", "es"),
        ("ES", "es"),
        ("en", "en"),
        ("es-ES", "es-ES"),
        ("es-es", "es-ES"),
        ("es_MX", "es-MX"),
        ("EN-us", "en-US"),
        ("spa", "spa"),
        ("zh-hans-cn", "zh-Hans-CN"),
        ("es-419", "es-419"),
        ("de-1996", "de-1996"),
        (" fr ", "fr"),
        (None, "es"),
        ("", "es"),
        ("   ", "es"),
        ("e", "es"),
        ("english", "es"),
        ("es-", "es"),
        ("-es", "es"),
        ("es--ES", "es"),
        ("es ES", "es"),
        ("12", "es"),
        ("es-<script>", "es"),
        ('es"/><x', "es"),
        ("es-ES-ES", "es"),
        ("es-" + "a" * 40, "es"),
    ],
)
def test_language_is_normalized_or_falls_back_to_spanish(value: str | None, expected: str) -> None:
    assert sanitize_epub_language(value) == expected


@pytest.mark.parametrize("text", ["a\x00b", "a\ud800b", "a\ufffeb", "a\x08b", "a\x1fb"])
def test_xml_illegal_characters_are_removed(text: str) -> None:
    assert strip_xml_illegal_chars(text) == "ab"


def test_legal_whitespace_controls_are_kept() -> None:
    assert strip_xml_illegal_chars("a\tb\nc\rd") == "a\tb\nc\rd"


# --- Capítulos ---------------------------------------------------------------------------------


def test_splits_on_level_one_headings() -> None:
    chapters = split("# Uno\n\nTexto uno.\n\n## Sub\n\nMás.\n\n# Dos\n\nTexto dos.\n")
    assert [c.filename for c in chapters] == ["ch001.xhtml", "ch002.xhtml"]
    assert titles(chapters) == ["Uno", "Dos"]
    assert chapters[0].markdown == "# Uno\n\nTexto uno.\n\n## Sub\n\nMás.\n"
    assert chapters[1].markdown == "# Dos\n\nTexto dos.\n"


def test_splits_on_level_two_when_there_is_no_level_one() -> None:
    chapters = split("## A\n\nx\n\n### A.1\n\ny\n\n## B\n\nz\n")
    assert titles(chapters) == ["A", "B"]
    assert "### A.1" in chapters[0].markdown


def test_level_one_wins_over_level_two() -> None:
    chapters = split("## Antes\n\nintro\n\n# Uno\n\n## Interno\n\n# Dos\n")
    assert titles(chapters) == ["Mi libro", "Uno", "Dos"]
    assert chapters[0].markdown == "## Antes\n\nintro\n"


def test_text_before_the_first_heading_becomes_the_first_chapter() -> None:
    chapters = split("Prefacio con ¿acentos?\n\n# Uno\n\nTexto\n")
    assert titles(chapters) == ["Mi libro", "Uno"]
    assert [c.filename for c in chapters] == ["ch001.xhtml", "ch002.xhtml"]
    assert chapters[0].markdown == "Prefacio con ¿acentos?\n"


def test_blank_text_before_the_first_heading_is_dropped() -> None:
    chapters = split("\n\n   \n# Uno\n\nTexto\n")
    assert titles(chapters) == ["Uno"] and chapters[0].filename == "ch001.xhtml"


@pytest.mark.parametrize("fence", ["```", "~~~", "````", "```python"])
def test_headings_inside_code_fences_do_not_split(fence: str) -> None:
    closing = fence.split("python")[0]
    markdown = f"# Real\n\n{fence}\n# no es capítulo\n## ni este\n{closing}\n\nFin\n"
    chapters = split(markdown)
    assert titles(chapters) == ["Real"]
    assert "# no es capítulo" in chapters[0].markdown


def test_fence_closing_needs_the_same_character_and_enough_marks() -> None:
    markdown = "# Uno\n\n````\n```\n# dentro\n```\n````\n\n# Dos\n"
    assert titles(split(markdown)) == ["Uno", "Dos"]
    tilde_inside_backticks = "# Uno\n\n```\n~~~\n# dentro\n~~~\n```\n\n# Dos\n"
    assert titles(split(tilde_inside_backticks)) == ["Uno", "Dos"]


def test_unclosed_fence_swallows_the_rest() -> None:
    assert titles(split("# Uno\n\n```\n# Dos\n# Tres\n")) == ["Uno"]


def test_backtick_fence_with_backtick_in_info_is_not_a_fence() -> None:
    assert titles(split("# Uno\n\n``` `x`\n\n# Dos\n")) == ["Uno", "Dos"]


@pytest.mark.parametrize(
    "line", ["#hashtag", "    # código con sangría", "####### siete", "texto # no", "\\# escapado"]
)
def test_lines_that_are_not_headings_do_not_split(line: str) -> None:
    chapters = split(f"{line}\n\ntexto\n")
    assert len(chapters) == 1 and titles(chapters) == ["Mi libro"]


def test_split_chapters_false_returns_a_single_chapter() -> None:
    markdown = "# Uno\n\nx\n\n# Dos\n\ny\n"
    chapters = split(markdown, split_chapters=False)
    assert len(chapters) == 1
    assert chapters[0].filename == "ch001.xhtml" and chapters[0].title == "Mi libro"
    assert chapters[0].markdown == markdown


def test_no_headings_returns_a_single_chapter_with_the_default_title() -> None:
    chapters = split("Solo texto.\n\nOtro párrafo.\n")
    assert len(chapters) == 1 and chapters[0].title == "Mi libro"
    assert chapters[0].markdown == "Solo texto.\n\nOtro párrafo.\n"


def test_empty_markdown_still_gives_one_valid_chapter() -> None:
    (chapter,) = split("")
    assert chapter.filename == "ch001.xhtml" and chapter.markdown == ""


@pytest.mark.parametrize(
    ("heading", "expected"),
    [
        ("# **Negrita** y *cursiva*", "Negrita y cursiva"),
        ("# Con `código`", "Con código"),
        ("# [Enlace](http://x.com) final", "Enlace final"),
        ("# Título \\#1", "Título #1"),
        ("# Cerrado con almohadillas ##", "Cerrado con almohadillas"),
        ("# snake_case_nombre", "snake_case_nombre"),
        ("# C#", "C#"),
        ("# ", "Mi libro"),
        ("#", "Mi libro"),
        ("# \x00\x01", "Mi libro"),
        ("   # Con sangría leve", "Con sangría leve"),
        ("# " + "x" * 400, "x" * 200),
    ],
)
def test_chapter_titles_are_plain_text(heading: str, expected: str) -> None:
    (chapter,) = split(f"{heading}\n\ntexto\n")
    assert chapter.title == expected


def test_windows_newlines_and_illegal_characters_are_normalized() -> None:
    chapters = split("# Uno\r\n\r\ntexto\x00 raro\r\n# Dos\r\n")
    assert titles(chapters) == ["Uno", "Dos"]
    assert "\r" not in chapters[0].markdown and "\x00" not in chapters[0].markdown


def test_numbering_is_deterministic_and_widens_past_999() -> None:
    markdown = "".join(f"# Capítulo {n}\n\ntexto\n\n" for n in range(1, 1002))
    chapters = split(markdown)
    assert len(chapters) == 1001
    assert chapters[0].filename == "ch001.xhtml" and chapters[998].filename == "ch999.xhtml"
    assert chapters[1000].filename == "ch1001.xhtml"
    assert [c.filename for c in chapters] == [c.filename for c in split(markdown)]


def test_default_title_is_sanitized() -> None:
    (chapter,) = split_markdown_into_chapters("texto", default_title="  \x00 ")
    assert chapter.title == "Documento"


# --- Documentos XML --------------------------------------------------------------------------------


CHAPTERS = (
    EpubChapter("ch001.xhtml", "Introducción ñandú", "# Introducción ñandú\n"),
    EpubChapter("ch002.xhtml", "Café & <té>", "# Café\n"),
)


def test_container_xml_points_to_the_package() -> None:
    root = parse(build_container_xml())
    rootfile = root.find(".//{urn:oasis:names:tc:opendocument:xmlns:container}rootfile")
    assert rootfile is not None
    assert rootfile.get("full-path") == "OEBPS/content.opf"
    assert rootfile.get("media-type") == "application/oebps-package+xml"


def test_content_opf_is_epub3_with_nav_css_manifest_and_spine() -> None:
    document = build_content_opf(
        "urn:uuid:1234", "Mi libro", "es-ES", "2026-05-01T10:20:30Z", CHAPTERS, "Ana Peña"
    )
    root = parse(document)
    assert root.get("version") == "3.0" and root.get("unique-identifier") == "book-id"
    assert root.get(XML_LANG) == "es-ES"
    metadata = root.find(f"{OPF}metadata")
    assert metadata is not None
    assert metadata.findtext(f"{DC}identifier") == "urn:uuid:1234"
    assert metadata.find(f"{DC}identifier") is not None
    assert metadata.findtext(f"{DC}title") == "Mi libro"
    assert metadata.findtext(f"{DC}language") == "es-ES"
    assert metadata.findtext(f"{DC}creator") == "Ana Peña"
    modified = [m for m in metadata.findall(f"{OPF}meta") if m.get("property") == "dcterms:modified"]
    assert [m.text for m in modified] == ["2026-05-01T10:20:30Z"]
    items = {i.get("id"): i for i in root.findall(f"{OPF}manifest/{OPF}item")}
    assert set(items) == {"nav", "css", "ch001", "ch002"}
    assert items["nav"].get("href") == "nav.xhtml" and items["nav"].get("properties") == "nav"
    assert items["css"].get("href") == "style.css" and items["css"].get("media-type") == "text/css"
    assert items["ch002"].get("href") == "ch002.xhtml"
    assert items["ch002"].get("media-type") == "application/xhtml+xml"
    assert [i.get("idref") for i in root.findall(f"{OPF}spine/{OPF}itemref")] == ["ch001", "ch002"]
    assert all(i.get("idref") in items for i in root.findall(f"{OPF}spine/{OPF}itemref"))


def test_content_opf_without_author_has_no_creator() -> None:
    root = parse(build_content_opf("id", "Libro", "es", "2026-05-01T10:20:30Z", CHAPTERS))
    assert root.find(f"{OPF}metadata/{DC}creator") is None


def test_xml_documents_escape_hostile_text_and_stay_well_formed() -> None:
    chapters = (EpubChapter("ch001.xhtml", HOSTILE, "x"),)
    opf = parse(build_content_opf('id"<>&', HOSTILE, "es", "2026", chapters, HOSTILE))
    assert opf.findtext(f"{OPF}metadata/{DC}title") == HOSTILE
    assert opf.findtext(f"{OPF}metadata/{DC}identifier") == 'id"<>&'
    nav = parse(build_nav_xhtml(HOSTILE, "es", chapters))
    assert nav.findtext(f"{XHTML}head/{XHTML}title") == HOSTILE
    link = nav.find(f".//{XHTML}a")
    assert link is not None and link.text == HOSTILE
    page = parse(build_chapter_xhtml(HOSTILE, "es", "<p>ok</p>\n"))
    assert page.findtext(f"{XHTML}head/{XHTML}title") == HOSTILE
    assert [e.tag for e in page.iter() if "script" in e.tag] == []


def test_language_attributes_cannot_break_out_of_the_document() -> None:
    page = parse(build_chapter_xhtml("T", 'es"><script>', "<p>ok</p>"))
    assert page.get("lang") == 'es"><script>'  # se escapó: sigue siendo un solo atributo
    assert [e.tag for e in page.iter() if "script" in e.tag] == []


def test_nav_xhtml_has_a_toc_with_one_link_per_chapter() -> None:
    nav = parse(build_nav_xhtml("Mi libro", "es", CHAPTERS))
    assert nav.tag == f"{XHTML}html" and nav.get("lang") == "es" and nav.get(XML_LANG) == "es"
    toc = nav.find(f".//{XHTML}nav")
    assert toc is not None and toc.get(f"{EPUB_NS}type") == "toc"
    links = toc.findall(f".//{XHTML}li/{XHTML}a")
    assert [(a.get("href"), a.text) for a in links] == [
        ("ch001.xhtml", "Introducción ñandú"),
        ("ch002.xhtml", "Café & <té>"),
    ]
    stylesheet = nav.find(f"{XHTML}head/{XHTML}link")
    assert stylesheet is not None and stylesheet.get("href") == "style.css"


def test_chapter_xhtml_wraps_the_body_with_the_stylesheet() -> None:
    page = parse(build_chapter_xhtml("Capítulo 1", "es", "<h1>Capítulo 1</h1>\n<p>¿Qué tal?</p>\n"))
    assert page.tag == f"{XHTML}html" and page.get("lang") == "es"
    assert page.findtext(f"{XHTML}head/{XHTML}title") == "Capítulo 1"
    stylesheet = page.find(f"{XHTML}head/{XHTML}link")
    assert stylesheet is not None
    assert stylesheet.get("rel") == "stylesheet" and stylesheet.get("href") == "style.css"
    assert page.findtext(f"{XHTML}body/{XHTML}p") == "¿Qué tal?"


def test_chapter_xhtml_drops_characters_xml_cannot_hold() -> None:
    page = parse(build_chapter_xhtml("T\x00", "es", "<p>a\x00b\ufffec</p>"))
    assert page.findtext(f"{XHTML}body/{XHTML}p") == "abc"
    assert page.findtext(f"{XHTML}head/{XHTML}title") == "T"


def test_all_documents_declare_utf8() -> None:
    for document in (
        build_container_xml(),
        build_content_opf("i", "t", "es", "2026", CHAPTERS),
        build_nav_xhtml("t", "es", CHAPTERS),
        build_chapter_xhtml("t", "es", ""),
    ):
        assert document.startswith('<?xml version="1.0" encoding="utf-8"?>')
