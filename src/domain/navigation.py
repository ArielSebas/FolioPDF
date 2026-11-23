"""Navegación de páginas del visor (números base 1). Módulo puro."""

from __future__ import annotations

from domain.errors import InvalidPageInputError, InvalidTotalPages

_ASCII_DIGITS = frozenset("0123456789")
_BLANKS = " \t"
_MAX_DIGITS = 18


def clamp_page(page: int, total_pages: int) -> int:
    """Limita ``page`` a ``[1, total_pages]``; "anterior" en 1 o "siguiente" en el final
    conservan la página actual."""
    if total_pages < 1:
        raise InvalidTotalPages(total_pages)
    return min(max(page, 1), total_pages)


def parse_page_input(text: str, total_pages: int) -> int:
    """Convierte lo escrito por el usuario en un número de página entre 1 y ``total_pages``.

    Acepta solo dígitos ASCII (con espacios o tabulaciones alrededor). Cualquier otra entrada,
    o un número fuera de rango, lanza ``InvalidPageInputError`` con el rango válido.
    """
    if total_pages < 1:
        raise InvalidTotalPages(total_pages)
    digits = text.strip(_BLANKS)
    if not digits or not all(char in _ASCII_DIGITS for char in digits):
        raise InvalidPageInputError(total_pages)
    if len(digits) > _MAX_DIGITS:  # evita convertir cadenas enormes; ya excede cualquier total
        raise InvalidPageInputError(total_pages)
    page = int(digits)
    if not 1 <= page <= total_pages:
        raise InvalidPageInputError(total_pages)
    return page
