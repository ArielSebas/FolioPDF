"""Validación y normalización de rutas de Windows. Puro: no toca el disco.

Usa ``ntpath`` (no ``os.path``), así el comportamiento es el de Windows en cualquier sistema.
"""

from __future__ import annotations

import ntpath
from collections.abc import Set as AbstractSet
from enum import StrEnum
from typing import NewType

from domain.errors import PathInvalidError

NormalizedPath = NewType("NormalizedPath", str)

_INVALID_CHARACTERS = frozenset('<>"|?*')
_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{n}" for n in range(1, 10)}
    | {f"LPT{n}" for n in range(1, 10)}
)


class PathProblem(StrEnum):
    """Valores de ``PathInvalidError.reason``."""

    EMPTY = "EMPTY"
    INVALID_CHARACTER = "INVALID_CHARACTER"
    RESERVED_NAME = "RESERVED_NAME"
    TOO_LONG = "TOO_LONG"
    NETWORK_PATH = "NETWORK_PATH"


def _strip_surrounding_quotes(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        return raw[1:-1]
    return raw


def _is_drive_colon(text: str, index: int) -> bool:
    return index == 1 and text[0].isascii() and text[0].isalpha()


def _check_characters(text: str) -> None:
    for index, char in enumerate(text):
        if char in _INVALID_CHARACTERS or ord(char) < 32:
            raise PathInvalidError(PathProblem.INVALID_CHARACTER, repr(char)[1:-1])
        if char == ":" and not _is_drive_colon(text, index):
            raise PathInvalidError(PathProblem.INVALID_CHARACTER, ":")


def _check_reserved_names(normalized: str) -> None:
    for segment in normalized.split("\\"):
        base = segment.split(".")[0].rstrip(" ")
        if base.upper() in _RESERVED_NAMES:
            raise PathInvalidError(PathProblem.RESERVED_NAME, base.upper())


def validate_windows_path(raw: str, max_length: int) -> NormalizedPath:
    """Valida y normaliza una ruta de Windows.

    Quita un único par de comillas dobles que rodee la ruta y normaliza con
    ``ntpath.normpath`` (separadores ``\\``, sin ``.`` ni ``..`` redundantes). Rechaza con
    ``PathInvalidError``: ruta vacía, ``< > " | ? *``, caracteres de control 0 a 31, ``:``
    fuera de la letra de unidad, segmentos con nombre reservado (con o sin extensión) y una
    longitud normalizada mayor que ``max_length`` (259: se rechazan 260 o más).
    La normalización es idempotente.
    """
    text = _strip_surrounding_quotes(raw)
    if not text:
        raise PathInvalidError(PathProblem.EMPTY)
    _check_characters(text)
    normalized = ntpath.normpath(text)
    _check_reserved_names(normalized)
    if len(normalized) > max_length:
        raise PathInvalidError(PathProblem.TOO_LONG, len(normalized))
    return NormalizedPath(normalized)


def same_path(a: NormalizedPath, b: NormalizedPath) -> bool:
    """Igualdad de rutas sin distinguir mayúsculas y minúsculas, como en Windows."""
    return ntpath.normcase(a) == ntpath.normcase(b)


def alternative_name(name: str, existing: AbstractSet[str]) -> str:
    """Devuelve ``nombre (n).ext`` con el menor ``n >= 1`` que no esté en ``existing``.

    La comparación no distingue mayúsculas y minúsculas. Sin extensión devuelve ``nombre (n)``.
    """
    taken = {ntpath.normcase(other) for other in existing}
    stem, extension = ntpath.splitext(name)
    number = 1
    while True:
        candidate = f"{stem} ({number}){extension}"
        if ntpath.normcase(candidate) not in taken:
            return candidate
        number += 1

def ensure_extension(path: str, extension: str) -> str:
    """``path`` con ``extension`` (con punto, p. ej. ``.pdf``) al final.

    Si ya termina en ella (sin distinguir mayúsculas) no cambia; en cualquier otro caso se
    añade al final, así que ``informe`` pasa a ``informe.pdf`` y ``x.bat`` a ``x.bat.pdf``: lo
    que FolioPDF guarda nunca lleva una extensión ejecutable.
    """
    if ntpath.splitext(path)[1].lower() == extension.lower():
        return path
    return path + extension
