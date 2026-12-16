"""EPUB a PDF: opciones, límites, nombres de entradas, DRM, índice, metadatos y enlaces (puro)."""
from __future__ import annotations

import pytest

from domain.epub_to_pdf import (
    MAX_EPUB_BYTES,
    MAX_EPUB_ENTRIES,
    MAX_EPUB_UNCOMPRESSED_BYTES,
    MAX_TOC_TITLE_CHARS,
    EpubFontSize,
    EpubPageSize,
    EpubToPdfOptions,
    check_epub_size,
    clean_metadata_text,
    has_epub_drm,
    is_allowed_link_uri,
    is_safe_epub_entry_name,
    normalize_toc,
)
from domain.errors import FileEmptyError, LimitExceededError
from domain.file_policy import LIMIT_KIND_SIZE
from tests.support.epub_factory import DRM_ENCRYPTION_XML, font_obfuscation_xml


# --- Opciones y límites --------------------------------------------------------------------


def test_page_sizes_in_pdf_points() -> None:
    assert (EpubPageSize.A4.width_pt, EpubPageSize.A4.height_pt) == (595, 842)
    assert (EpubPageSize.LETTER.width_pt, EpubPageSize.LETTER.height_pt) == (612, 792)


def test_font_sizes_in_points() -> None:
    assert EpubFontSize.SMALL.points == 9.5
    assert EpubFontSize.NORMAL.points == 11.0
    assert EpubFontSize.LARGE.points == 13.0


def test_default_options_are_a4_normal_and_immutable() -> None:
    options = EpubToPdfOptions()
    assert options.page_size is EpubPageSize.A4
    assert options.font_size is EpubFontSize.NORMAL
    with pytest.raises(AttributeError):
        options.font_size = EpubFontSize.LARGE  # type: ignore[misc]


def test_defensive_limits() -> None:
    assert MAX_EPUB_BYTES == 50 * 1024 * 1024
    assert MAX_EPUB_UNCOMPRESSED_BYTES == 150 * 1024 * 1024
    assert MAX_EPUB_ENTRIES == 2000


def test_empty_epub_is_rejected() -> None:
    with pytest.raises(FileEmptyError):
        check_epub_size("libro.epub", 0)


def test_size_limit_is_inclusive() -> None:
    check_epub_size("libro.epub", 1)
    check_epub_size("libro.epub", MAX_EPUB_BYTES)
    with pytest.raises(LimitExceededError) as error:
        check_epub_size("libro.epub", MAX_EPUB_BYTES + 1)
    assert error.value.kind == LIMIT_KIND_SIZE and error.value.limit == MAX_EPUB_BYTES
    with pytest.raises(LimitExceededError):
        check_epub_size("libro.epub", 11, max_bytes=10)


def test_negative_size_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        check_epub_size("libro.epub", -1)


# --- Nombres de entradas del ZIP --------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["mimetype", "META-INF/container.xml", "OEBPS/Text/capítulo 1.xhtml", "OEBPS/", "a..b/c.css"],
)
def test_safe_entry_names(name: str) -> None:
    assert is_safe_epub_entry_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "../fuera.txt",
        "OEBPS/../../fuera.txt",
        "OEBPS\\..\\fuera.txt",
        "..",
        "/etc/passwd",
        "\\Windows\\win.ini",
        "C:/Windows/win.ini",
        "c:fuera.txt",
        "OEBPS/a\x00.xhtml",
    ],
)
def test_unsafe_entry_names(name: str) -> None:
    assert not is_safe_epub_entry_name(name)


# --- DRM -------------------------------------------------------------------------------------------


def test_real_drm_is_detected() -> None:
    assert has_epub_drm(DRM_ENCRYPTION_XML.encode())


@pytest.mark.parametrize(
    "algorithm", ["http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"]
)
def test_font_obfuscation_is_not_drm(algorithm: str) -> None:
    assert not has_epub_drm(font_obfuscation_xml(algorithm).encode())


def test_any_real_encryption_next_to_obfuscation_is_drm() -> None:
    mixed = font_obfuscation_xml().replace(
        "</encryption>", DRM_ENCRYPTION_XML.split(">", 1)[1]
    )
    assert has_epub_drm(mixed.encode())


def test_encryption_xml_without_encrypted_data_is_not_drm() -> None:
    root = '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"/>'
    assert not has_epub_drm(root.encode())


def test_nested_key_method_does_not_hide_the_data_algorithm() -> None:
    """Solo cuenta el ``EncryptionMethod`` hijo directo de ``EncryptedData``."""
    nested_obfuscation_key = (
        '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#">'
        '<KeyInfo><EncryptedKey><EncryptionMethod '
        'Algorithm="http://www.idpf.org/2008/embedding"/></EncryptedKey></KeyInfo>'
        '<EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes256-cbc"/>'
        "</EncryptedData></encryption>"
    )
    assert has_epub_drm(nested_obfuscation_key.encode())


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"   \n",
        b"<encryption><EncryptedData>",  # cortado
        b"\xff\xfe no es xml",
        b"<encryption><EncryptedData/></encryption>",  # sin algoritmo
        (
            b'<?xml version="1.0"?><!DOCTYPE e [<!ENTITY x "y">]>'
            b"<encryption>&x;</encryption>"
        ),
        b'<!DOCTYPE e SYSTEM "http://ejemplo.com/e.dtd"><encryption/>',
        b"<encryption/>" + b" " * (1024 * 1024),
    ],
    ids=["vacio", "espacios", "cortado", "binario", "sin-algoritmo", "entidad", "dtd-externo", "enorme"],
)
def test_empty_corrupt_or_untrusted_xml_is_treated_as_drm(data: bytes) -> None:
    assert has_epub_drm(data)


# --- Metadatos, índice y enlaces -------------------------------------------------------------------


def test_clean_metadata_text() -> None:
    assert clean_metadata_text("  Cien\n años\tde\x00 soledad  ") == "Cien años de soledad"
    assert clean_metadata_text("ñ" * 500) == "ñ" * 300
    assert clean_metadata_text(None) == "" and clean_metadata_text(42) == ""


def test_normalize_toc_keeps_valid_entries_and_fixes_levels() -> None:
    raw: list[list[object]] = [
        [2, "Prólogo", 1],  # no puede empezar en nivel 2
        [1, "Capítulo 1", 2],
        [4, "Sección honda", 3],  # salta niveles
        [1, "  ", 4],  # sin título
        [1, "Fuera", 99],  # página inexistente
        [1, "Sin destino", -1],
        ["1", "Nivel como texto", 2],
        [1, "Corta"],  # incompleta
        [1, "Capítulo 2\n", 5],
    ]
    assert normalize_toc(raw, page_count=10) == [
        (1, "Prólogo", 1),
        (1, "Capítulo 1", 2),
        (2, "Sección honda", 3),
        (1, "Capítulo 2", 5),
    ]


def test_normalize_toc_limits_title_length() -> None:
    ((_, title, _),) = normalize_toc([[1, "x" * 1000, 1]], page_count=1)
    assert len(title) == MAX_TOC_TITLE_CHARS


@pytest.mark.parametrize(
    ("uri", "allowed"),
    [
        ("https://ejemplo.com/a", True),
        ("http://ejemplo.com", True),
        ("MAILTO:alguien@ejemplo.com", True),
        ("file:///C:/Windows/notepad.exe", False),
        ("javascript:alert(1)", False),
        ("C:\\Windows\\notepad.exe", False),
        ("notas.pdf", False),
        ("https://ejemplo.com/\x00", False),
        ("", False),
        (None, False),
    ],
)
def test_only_web_and_mail_links_are_allowed(uri: object, allowed: bool) -> None:
    assert is_allowed_link_uri(uri) is allowed
