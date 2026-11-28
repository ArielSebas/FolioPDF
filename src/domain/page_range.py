"""Parseo y formateo de rangos de páginas en formato humano ("1-3,5").

Módulo puro: no importa PySide6, PyMuPDF ni toca el sistema de archivos.

Reglas de sintaxis: ``rango := item ("," item)*`` y ``item := N | N "-" N``, con ``N`` formado
solo por dígitos ASCII. Los espacios y tabulaciones se ignoran entre símbolos, pero no
dentro de un número ("1 2" es una sintaxis inválida).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from domain.errors import (
    EmptyRange,
    InvalidRangeSyntax,
    InvalidTotalPages,
    InvertedRange,
    PageOutOfBounds,
)

MAX_RANGE_TEXT_LENGTH = 1000
MIN_TOTAL_PAGES = 1
MAX_TOTAL_PAGES = 100_000

_DIGITS = frozenset("0123456789")
_BLANKS = frozenset(" \t")


@dataclass(frozen=True)
class _Item:
    start: str
    end: str  # igual a ``start`` cuando el elemento es una sola página


def _scan(text: str) -> list[_Item]:
    """Analiza la sintaxis de izquierda a derecha.

    Lanza ``EmptyRange`` si solo hay espacios o tabulaciones, e ``InvalidRangeSyntax`` con la
    posición base 1 del primer carácter que incumple la sintaxis. Si la entrada termina con
    un separador sin su operando ("1-", "1,"), la posición es la de ese separador.
    """
    items: list[_Item] = []
    # Estados: 0 espera número de inicio, 1 tras número de inicio, 2 espera número final,
    # 3 tras número final.
    state = 0
    first_digits = ""
    last_separator_position = 0
    significant_seen = False
    index = 0
    length = len(text)

    while index < length:
        char = text[index]
        position = index + 1
        if char in _BLANKS:
            index += 1
            continue
        significant_seen = True

        if char in _DIGITS:
            if state not in (0, 2):
                raise InvalidRangeSyntax(position)
            end = index
            while end < length and text[end] in _DIGITS:
                end += 1
            digits = text[index:end]
            index = end
            if state == 0:
                first_digits = digits
                state = 1
            else:
                items.append(_Item(first_digits, digits))
                state = 3
            continue

        if char == ",":
            if state not in (1, 3):
                raise InvalidRangeSyntax(position)
            if state == 1:
                items.append(_Item(first_digits, first_digits))
            state = 0
            last_separator_position = position
        elif char == "-":
            if state != 1:
                raise InvalidRangeSyntax(position)
            state = 2
            last_separator_position = position
        else:
            raise InvalidRangeSyntax(position)
        index += 1

    if not significant_seen:
        raise EmptyRange()
    if state in (0, 2):
        raise InvalidRangeSyntax(last_separator_position)
    if state == 1:
        items.append(_Item(first_digits, first_digits))
    return items


def _syntax_checked(text: str) -> list[_Item]:
    """Aplica ``_scan`` y el límite de ``MAX_RANGE_TEXT_LENGTH`` caracteres.

    Un texto más largo se rechaza como sintaxis inválida en la posición ``MAX + 1``, salvo que
    un error de sintaxis anterior ocurra antes.
    """
    overflow_position = MAX_RANGE_TEXT_LENGTH + 1
    too_long = len(text) > MAX_RANGE_TEXT_LENGTH
    try:
        items = _scan(text)
    except InvalidRangeSyntax as error:
        if too_long and error.position > overflow_position:
            raise InvalidRangeSyntax(overflow_position) from None
        raise
    if too_long:
        raise InvalidRangeSyntax(overflow_position)
    return items


def parse_page_ranges(text: str, total_pages: int) -> list[int]:
    """Convierte un Rango_Humano en Indices_Base_0 ordenados y sin duplicados.

    Orden de validación: total de páginas, sintaxis (todo el texto), y por cada elemento de
    izquierda a derecha: límites de cada número y luego rango invertido. Ante cualquier error
    no se devuelve resultado parcial.
    """
    if not MIN_TOTAL_PAGES <= total_pages <= MAX_TOTAL_PAGES:
        raise InvalidTotalPages(total_pages)

    items = _syntax_checked(text)

    pages: set[int] = set()
    for item in items:
        first = int(item.start)
        last = int(item.end)
        for page in (first, last):
            if page < 1 or page > total_pages:
                raise PageOutOfBounds(page, total_pages)
        if first > last:
            raise InvertedRange(f"{item.start}-{item.end}")
        pages.update(range(first - 1, last))
    return sorted(pages)


def format_page_ranges(indices: Sequence[int], total_pages: int) -> str:
    """Devuelve el Rango_Humano canónico de unos Indices_Base_0.

    Sin espacios; las series de 2 o más páginas consecutivas se compactan como
    ``inicio-fin``. Acepta cualquier orden y repetidos (se normalizan). Una secuencia vacía
    produce ``""``.
    """
    if not MIN_TOTAL_PAGES <= total_pages <= MAX_TOTAL_PAGES:
        raise InvalidTotalPages(total_pages)
    for index in indices:
        if index < 0 or index >= total_pages:
            raise PageOutOfBounds(index + 1, total_pages)

    ordered = sorted(set(indices))
    parts: list[str] = []
    run_start = 0
    while run_start < len(ordered):
        run_end = run_start
        while run_end + 1 < len(ordered) and ordered[run_end + 1] == ordered[run_end] + 1:
            run_end += 1
        first = ordered[run_start] + 1
        last = ordered[run_end] + 1
        parts.append(str(first) if first == last else f"{first}-{last}")
        run_start = run_end + 1
    return ",".join(parts)


def format_page_selection(indices: Sequence[int], total_pages: int) -> str:
    """Rango legible de una selección de páginas (Indices_Base_0): ``[0, 1, 2, 4, 5]`` da
    ``"1-3, 5-6"``. Igual que ``format_page_ranges`` pero con ", " entre elementos; el
    resultado se vuelve a leer con ``parse_page_ranges``."""
    return format_page_ranges(indices, total_pages).replace(",", ", ")
