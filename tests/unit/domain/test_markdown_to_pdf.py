"""Markdown a PDF: tamaños, márgenes, límites de entrada y referencias de imágenes (puro)."""
from __future__ import annotations

import pytest

from domain.errors import FileEmptyError, LimitExceededError, NotATextFileError
from domain.file_policy import LIMIT_KIND_SIZE
from domain.markdown_to_pdf import (
    MAX_MARKDOWN_BYTES,
    MarkdownMargins,
    MarkdownPageSize,
    MarkdownToPdfOptions,
    check_markdown_size,
    decode_markdown,
    local_image_reference,
)


def test_page_sizes_in_pdf_points() -> None:
    assert (MarkdownPageSize.A4.width_pt, MarkdownPageSize.A4.height_pt) == (595, 842)
    assert (MarkdownPageSize.LETTER.width_pt, MarkdownPageSize.LETTER.height_pt) == (612, 792)


def test_margins_in_pdf_points() -> None:
    assert MarkdownMargins.NARROW.points == 36
    assert MarkdownMargins.NORMAL.points == 54
    assert MarkdownMargins.WIDE.points == 72


def test_default_options_and_content_area() -> None:
    options = MarkdownToPdfOptions()
    assert options.page_size is MarkdownPageSize.A4
    assert options.margins is MarkdownMargins.NORMAL
    assert (options.content_width_pt, options.content_height_pt) == (595 - 108, 842 - 108)
    wide = MarkdownToPdfOptions(MarkdownPageSize.LETTER, MarkdownMargins.WIDE)
    assert (wide.content_width_pt, wide.content_height_pt) == (612 - 144, 792 - 144)


def test_options_are_immutable() -> None:
    with pytest.raises(AttributeError):
        MarkdownToPdfOptions().page_size = MarkdownPageSize.LETTER  # type: ignore[misc]


def test_empty_file_is_rejected() -> None:
    with pytest.raises(FileEmptyError):
        check_markdown_size("notas.md", 0)


def test_limit_is_accepted_and_one_more_byte_is_rejected() -> None:
    check_markdown_size("notas.md", 1)
    check_markdown_size("notas.md", MAX_MARKDOWN_BYTES)
    with pytest.raises(LimitExceededError) as error:
        check_markdown_size("notas.md", MAX_MARKDOWN_BYTES + 1)
    assert error.value.kind == LIMIT_KIND_SIZE
    assert error.value.limit == MAX_MARKDOWN_BYTES


def test_negative_size_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        check_markdown_size("notas.md", -1)


def test_decode_accepts_utf8_with_and_without_bom_and_normalizes_newlines() -> None:
    assert decode_markdown("a.md", "Año\r\nnuevo\r".encode()) == "Año\nnuevo\n"
    assert decode_markdown("a.md", b"\xef\xbb\xbf# Hola") == "# Hola"


@pytest.mark.parametrize("data", [b"\xff\xfe\x00\x00", b"abc\x00def", "ñ".encode("latin-1")])
def test_decode_rejects_binary_or_invalid_utf8(data: bytes) -> None:
    with pytest.raises(NotATextFileError):
        decode_markdown("a.md", data)


def test_decode_rejects_blank_text_as_empty() -> None:
    with pytest.raises(FileEmptyError):
        decode_markdown("a.md", b"\xef\xbb\xbf  \n\t\n")


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ("img.png", "img.png"),
        ("./fotos/a%20b.png", "fotos/a b.png"),
        ("fotos\\a.png", "fotos/a.png"),
    ],
)
def test_local_references_are_normalized(src: str, expected: str) -> None:
    assert local_image_reference(src) == expected


@pytest.mark.parametrize(
    "src",
    [
        "",
        "http://ejemplo.com/x.png",
        "HTTPS://ejemplo.com/x.png",
        "ftp://ejemplo.com/x.png",
        "//ejemplo.com/x.png",
        "file:///C:/secreto.png",
        "data:image/png;base64,AAAA",
        "\\\\servidor\\recurso\\x.png",
        "%5C%5Cservidor%5Cx.png",
        "C:\\Windows\\x.png",
        "/etc/x.png",
        "../fuera.png",
        "fotos/../../fuera.png",
        "fotos\\..\\..\\fuera.png",
        "%2E%2E/fuera.png",
        "a\x00.png",
    ],
)
def test_remote_absolute_or_escaping_references_are_rejected(src: str) -> None:
    assert local_image_reference(src) is None