from __future__ import annotations

import ntpath

import pytest

from domain.errors import ErrorCode, PathInvalidError
from domain.paths import (
    NormalizedPath,
    PathProblem,
    alternative_name,
    same_path,
    validate_windows_path,
)

MAX = 259


def _path_of_length(length: int) -> str:
    """Ruta con espacios, tildes y ñ de exactamente ``length`` caracteres."""
    prefix = "C:\\Mis documentos\\Año ñandú áéíóú\\"
    suffix = ".pdf"
    filler = "ñ" * (length - len(prefix) - len(suffix))
    path = prefix + filler + suffix
    assert len(path) == length
    return path


def _reason(raw: str, max_length: int = MAX) -> PathInvalidError:
    with pytest.raises(PathInvalidError) as info:
        validate_windows_path(raw, max_length)
    assert info.value.code is ErrorCode.PATH_INVALID
    return info.value


def test_path_of_259_characters_is_accepted() -> None:
    raw = _path_of_length(259)
    assert validate_windows_path(raw, MAX) == raw


def test_path_of_260_characters_is_rejected() -> None:
    error = _reason(_path_of_length(260))
    assert (error.reason, error.detail) == (PathProblem.TOO_LONG, 260)
    assert _reason(_path_of_length(261)).reason == PathProblem.TOO_LONG


def test_length_limit_is_configurable() -> None:
    raw = _path_of_length(150)
    assert validate_windows_path(raw, 150) == raw
    assert _reason(raw, 149).reason == PathProblem.TOO_LONG


@pytest.mark.parametrize(
    "raw",
    [
        "C:\\Mis documentos\\informe final.pdf",
        "C:\\Usuarios\\Ñandú\\Canción número 1.pdf",
        "D:\\a\\b.PDF",
        "\\\\servidor\\recurso\\archivo.pdf",
        "relativo\\archivo.pdf",
        "C:\\carpeta\\CONSOLA.pdf",
        "C:\\carpeta\\COM10.pdf",
        "C:\\carpeta\\COM0",
        "C:\\carpeta\\LPT",
        "C:\\carpeta\\con_tabla.pdf",
        "C:\\a&b;c%d 'e'.pdf",
    ],
)
def test_valid_paths_are_accepted(raw: str) -> None:
    assert validate_windows_path(raw, MAX) == ntpath.normpath(raw)


@pytest.mark.parametrize(
    "raw,char",
    [
        ("C:\\a<b.pdf", "<"),
        ("C:\\a>b.pdf", ">"),
        ('C:\\a"b.pdf', '"'),
        ("C:\\a|b.pdf", "|"),
        ("C:\\a?b.pdf", "?"),
        ("C:\\a*b.pdf", "*"),
        ("C:\\x:y", ":"),
        ("C:\\x\\a:b.pdf", ":"),
        ("1:\\x.pdf", ":"),
        ("ñ:\\x.pdf", ":"),
        (":\\x.pdf", ":"),
        ("C::\\x.pdf", ":"),
        ("ab:c", ":"),
        ("C:\\a\x00b", "\\x00"),
        ("C:\\a\x1fb", "\\x1f"),
        ("C:\\a\nb", "\\n"),
        ("C:\\a\tb", "\\t"),
        ('"C:\\a.pdf', '"'),
        ('C:\\a.pdf"', '"'),
    ],
)
def test_invalid_characters_are_rejected(raw: str, char: str) -> None:
    error = _reason(raw)
    assert (error.reason, error.detail) == (PathProblem.INVALID_CHARACTER, char)


@pytest.mark.parametrize(
    "raw,name",
    [
        ("CON", "CON"),
        ("con", "CON"),
        ("C:\\x\\NUL", "NUL"),
        ("C:\\x\\PRN.txt", "PRN"),
        ("C:\\x\\aux.tar.gz", "AUX"),
        ("COM1", "COM1"),
        ("C:\\COM9\\a.pdf", "COM9"),
        ("C:\\x\\lpt1.pdf", "LPT1"),
        ("C:\\x\\LPT9", "LPT9"),
        ("C:\\x\\CON .pdf", "CON"),
    ],
)
def test_reserved_names_are_rejected(raw: str, name: str) -> None:
    error = _reason(raw)
    assert (error.reason, error.detail) == (PathProblem.RESERVED_NAME, name)


@pytest.mark.parametrize("raw", ["", '""'])
def test_empty_path_is_rejected(raw: str) -> None:
    assert _reason(raw).reason == PathProblem.EMPTY


def test_normalization_uses_backslashes_and_resolves_dots() -> None:
    assert validate_windows_path("C:/a/./b/../c.pdf", MAX) == "C:\\a\\c.pdf"
    assert validate_windows_path("C:\\a\\\\b\\", MAX) == "C:\\a\\b"


def test_surrounding_quotes_are_removed_and_case_is_kept() -> None:
    assert validate_windows_path('"C:\\Mi Carpeta\\A.PDF"', MAX) == "C:\\Mi Carpeta\\A.PDF"


@pytest.mark.parametrize("raw", ["C:/a/./b/../c.pdf", "c:\\A\\\\b.pdf", '"D:/x y/z.pdf"', "a/../b"])
def test_normalization_is_idempotent(raw: str) -> None:
    once = validate_windows_path(raw, MAX)
    assert validate_windows_path(once, MAX) == once


def test_length_is_measured_after_normalization() -> None:
    redundant = "C:\\" + "a\\..\\" * 200 + "b.pdf"
    assert len(redundant) > MAX
    assert validate_windows_path(redundant, MAX) == "C:\\b.pdf"


def _n(raw: str) -> NormalizedPath:
    return validate_windows_path(raw, MAX)


def test_same_path_ignores_case_slashes_and_redundant_segments() -> None:
    assert same_path(_n("C:\\Docs\\Archivo.PDF"), _n("c:/docs/archivo.pdf"))
    assert same_path(_n("C:\\Docs\\x\\..\\a.pdf"), _n("C:\\DOCS\\.\\a.PDF"))
    assert same_path(_n("C:\\Ñandú\\a.pdf"), _n("C:\\ñandú\\A.pdf"))


def test_same_path_distinguishes_different_files() -> None:
    assert not same_path(_n("C:\\a\\b.pdf"), _n("C:\\a\\c.pdf"))
    assert not same_path(_n("C:\\a\\b.pdf"), _n("D:\\a\\b.pdf"))


@pytest.mark.parametrize(
    "name,existing,expected",
    [
        ("informe.pdf", set(), "informe (1).pdf"),
        ("informe.pdf", {"informe.pdf"}, "informe (1).pdf"),
        ("informe.pdf", {"informe.pdf", "informe (1).pdf"}, "informe (2).pdf"),
        ("informe.pdf", {"informe (1).pdf", "informe (3).pdf"}, "informe (2).pdf"),
        ("informe.pdf", {"INFORME (1).PDF"}, "informe (2).pdf"),
        ("carpeta", {"carpeta"}, "carpeta (1)"),
        ("carpeta", {"Carpeta (1)", "carpeta (2)"}, "carpeta (3)"),
        ("mi ñandú.docx", {"mi ñandú.docx"}, "mi ñandú (1).docx"),
        ("a.tar.gz", set(), "a.tar (1).gz"),
        ("a (1).pdf", {"a (1).pdf"}, "a (1) (1).pdf"),
    ],
)
def test_alternative_name_uses_the_smallest_free_suffix(
    name: str, existing: set[str], expected: str
) -> None:
    assert alternative_name(name, existing) == expected