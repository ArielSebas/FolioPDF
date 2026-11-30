"""Numeración de páginas: opciones, formato del texto, plan y posición. Módulo puro.

El número se escribe como texto vectorial. Las coordenadas de este módulo son las de la página
tal como se ve (origen arriba a la izquierda, ``y`` hacia abajo, en puntos), sin importar su
rotación: el motor PDF se encarga de girarlas.

Numeración: la primera página elegida recibe ``start_number`` y cada una de las siguientes, el
número siguiente. ``total`` («1 / N», «Página 1 de N») es el último número que se imprime, de
modo que sin portada y con inicio en 1 un documento de 10 páginas muestra «9» como total.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from domain.errors import (
    EmptyRange,
    InvalidFontSizeError,
    InvalidMarginError,
    InvalidStartNumberError,
    NoPagesSelectedError,
)
from domain.page_range import parse_page_ranges

MIN_FONT_SIZE: Final = 8
MAX_FONT_SIZE: Final = 24
DEFAULT_FONT_SIZE: Final = 10
MIN_MARGIN_PT: Final = 18
MAX_MARGIN_PT: Final = 72
DEFAULT_MARGIN_PT: Final = 36
MIN_START_NUMBER: Final = 1
MAX_START_NUMBER: Final = 99_999
DEFAULT_START_NUMBER: Final = 1
_TEXT_ASCENT: Final = 0.72
"""Altura de las mayúsculas respecto del tamaño de letra (Helvetica)."""
_TEXT_DESCENT: Final = 0.22


class PageNumberPosition(StrEnum):
    TOP_LEFT = "TOP_LEFT"
    TOP_CENTER = "TOP_CENTER"
    TOP_RIGHT = "TOP_RIGHT"
    BOTTOM_LEFT = "BOTTOM_LEFT"
    BOTTOM_CENTER = "BOTTOM_CENTER"
    BOTTOM_RIGHT = "BOTTOM_RIGHT"


class PageNumberFormat(StrEnum):
    NUMBER = "NUMBER"  # 1
    NUMBER_OF_TOTAL = "NUMBER_OF_TOTAL"  # 1 / N
    PAGE = "PAGE"  # Página 1
    PAGE_OF_TOTAL = "PAGE_OF_TOTAL"  # Página 1 de N


class PageNumberScope(StrEnum):
    ALL = "ALL"
    SKIP_FIRST = "SKIP_FIRST"
    CUSTOM = "CUSTOM"


DEFAULT_POSITION: Final = PageNumberPosition.BOTTOM_CENTER
DEFAULT_FORMAT: Final = PageNumberFormat.NUMBER
DEFAULT_SCOPE: Final = PageNumberScope.ALL


def format_page_number(number_format: PageNumberFormat, number: int, total: int) -> str:
    """Texto que se imprime para ``number`` (``total`` solo lo usan los formatos «de N»)."""
    if number_format is PageNumberFormat.NUMBER:
        return str(number)
    if number_format is PageNumberFormat.NUMBER_OF_TOTAL:
        return f"{number} / {total}"
    if number_format is PageNumberFormat.PAGE:
        return f"Página {number}"
    return f"Página {number} de {total}"


def _checked_int(value: object, minimum: int, maximum: int) -> int | None:
    """``value`` si es un entero (no booleano) dentro de ``[minimum, maximum]``; si no, ``None``."""
    if isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum:
        return value
    return None


@dataclass(frozen=True)
class PageNumberOptions:
    """Opciones ya validadas: un valor fuera de rango lanza un error de dominio al crearlas.

    ``range_text`` solo se usa con ``PageNumberScope.CUSTOM`` (su sintaxis y sus límites se
    comprueban al armar el plan, cuando se conoce el total de páginas).
    """

    position: PageNumberPosition = DEFAULT_POSITION
    number_format: PageNumberFormat = DEFAULT_FORMAT
    start_number: int = DEFAULT_START_NUMBER
    scope: PageNumberScope = DEFAULT_SCOPE
    range_text: str | None = None
    font_size: int = DEFAULT_FONT_SIZE
    margin_pt: int = DEFAULT_MARGIN_PT

    def __post_init__(self) -> None:
        if _checked_int(self.start_number, MIN_START_NUMBER, MAX_START_NUMBER) is None:
            raise InvalidStartNumberError(self.start_number, MIN_START_NUMBER, MAX_START_NUMBER)
        if _checked_int(self.font_size, MIN_FONT_SIZE, MAX_FONT_SIZE) is None:
            raise InvalidFontSizeError(self.font_size, MIN_FONT_SIZE, MAX_FONT_SIZE)
        if _checked_int(self.margin_pt, MIN_MARGIN_PT, MAX_MARGIN_PT) is None:
            raise InvalidMarginError(self.margin_pt, MIN_MARGIN_PT, MAX_MARGIN_PT)
        if self.scope is PageNumberScope.CUSTOM and not (self.range_text or "").strip():
            raise EmptyRange


@dataclass(frozen=True)
class PageNumberStamp:
    """Número que se escribe en una página (índice base 0)."""

    page_index: int
    text: str


@dataclass(frozen=True)
class PageNumberPlan:
    options: PageNumberOptions
    stamps: tuple[PageNumberStamp, ...]  # nunca vacío, en orden de página


@dataclass(frozen=True)
class PageNumberResult:
    output_path: Path
    pages_numbered: int
    total_pages: int

    def __post_init__(self) -> None:
        if self.pages_numbered < 0 or self.total_pages < 0:
            raise ValueError("los conteos de páginas no pueden ser negativos")


def selected_pages(options: PageNumberOptions, total_pages: int) -> list[int]:
    """Índices base 0 (ordenados y sin repetir) de las páginas que reciben número.

    Lanza ``NoPagesSelectedError`` si ninguna queda elegida (p. ej. omitir la portada de un
    documento de una sola página) y los errores de rango del dominio si el rango no sirve.
    """
    if options.scope is PageNumberScope.CUSTOM:
        pages = parse_page_ranges(options.range_text or "", total_pages)
    elif options.scope is PageNumberScope.SKIP_FIRST:
        pages = list(range(1, total_pages))
    else:
        pages = list(range(total_pages))
    if not pages:
        raise NoPagesSelectedError
    return pages


def build_page_number_plan(options: PageNumberOptions, total_pages: int) -> PageNumberPlan:
    pages = selected_pages(options, total_pages)
    last_number = options.start_number + len(pages) - 1
    stamps = tuple(
        PageNumberStamp(
            index,
            format_page_number(options.number_format, options.start_number + offset, last_number),
        )
        for offset, index in enumerate(pages)
    )
    return PageNumberPlan(options, stamps)


def page_number_origin(
    position: PageNumberPosition,
    page_width: float,
    page_height: float,
    margin: float,
    font_size: float,
    text_width: float,
) -> tuple[float, float]:
    """Esquina inferior izquierda del texto (inicio de la línea base) en coordenadas visuales.

    El texto queda siempre dentro del margen: si la página es demasiado estrecha para el
    texto, se alinea al margen izquierdo.
    """
    name = position.value
    if name.endswith("LEFT"):
        x = margin
    elif name.endswith("RIGHT"):
        x = page_width - margin - text_width
    else:
        x = (page_width - text_width) / 2
    x = max(margin, min(x, page_width - margin - text_width))
    if name.startswith("TOP"):
        y = margin + _TEXT_ASCENT * font_size
    else:
        y = page_height - margin - _TEXT_DESCENT * font_size
    return x, y
