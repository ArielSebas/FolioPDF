"""Marca de agua de texto: opciones, plan y geometría por página. Módulo puro.

La marca se escribe como texto vectorial con transparencia real. Las coordenadas son las de la
página tal como se ve (origen arriba a la izquierda, ``y`` hacia abajo, en puntos) y los
ángulos se miden en sentido antihorario, como los ve la persona: 45° sube hacia la derecha.
El motor PDF traduce todo a la rotación real de cada página.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from domain.errors import (
    EmptyRange,
    InvalidOpacityError,
    InvalidTotalPages,
    WatermarkTextEmptyError,
    WatermarkTextTooLongError,
    WatermarkTextUnsupportedError,
)
from domain.page_range import MAX_TOTAL_PAGES, MIN_TOTAL_PAGES, parse_page_ranges

MAX_TEXT_LENGTH: Final = 80
MIN_OPACITY: Final = 10
MAX_OPACITY: Final = 80
DEFAULT_OPACITY: Final = 25
DIAGONAL_ANGLE: Final = 45.0
TILE_ANGLE: Final = 30.0
MIN_FONT_SIZE: Final = 8.0
MAX_TILES: Final = 80

_USABLE_FRACTION: Final = 0.92
"""Parte de cada lado de la página que puede ocupar una marca centrada."""
_LINE_HEIGHT: Final = 0.8
"""Alto de la línea respecto del tamaño de letra (mayúsculas y minúsculas con astas)."""
_MAX_FONT_FRACTION: Final = 0.30
"""Una marca centrada nunca supera esta fracción del lado menor (textos muy cortos)."""
_TILE_MAX_FONT_FRACTION: Final = 0.08
_TILE_GAP_X: Final = 1.5
_TILE_GAP_Y: Final = 4.0


class WatermarkLayout(StrEnum):
    DIAGONAL = "DIAGONAL"
    HORIZONTAL = "HORIZONTAL"
    TILED = "TILED"


class WatermarkSize(StrEnum):
    SMALL = "SMALL"
    MEDIUM = "MEDIUM"
    LARGE = "LARGE"


class WatermarkColor(StrEnum):
    GRAY = "GRAY"
    SOFT_RED = "SOFT_RED"
    BLUE = "BLUE"

    @property
    def rgb(self) -> tuple[int, int, int]:
        """Color en 0 a 255."""
        return _COLORS[self]


class WatermarkScope(StrEnum):
    ALL = "ALL"
    CUSTOM = "CUSTOM"


_COLORS: Final[dict[WatermarkColor, tuple[int, int, int]]] = {
    WatermarkColor.GRAY: (115, 115, 115),
    WatermarkColor.SOFT_RED: (204, 68, 68),
    WatermarkColor.BLUE: (38, 89, 191),
}
_CENTERED_SCALE: Final[dict[WatermarkSize, float]] = {
    WatermarkSize.SMALL: 0.40,
    WatermarkSize.MEDIUM: 0.65,
    WatermarkSize.LARGE: 0.90,
}
_TILE_TEXT_WIDTH: Final[dict[WatermarkSize, float]] = {
    WatermarkSize.SMALL: 0.18,
    WatermarkSize.MEDIUM: 0.26,
    WatermarkSize.LARGE: 0.36,
}

DEFAULT_LAYOUT: Final = WatermarkLayout.DIAGONAL
DEFAULT_SIZE: Final = WatermarkSize.MEDIUM
DEFAULT_COLOR: Final = WatermarkColor.GRAY
DEFAULT_SCOPE: Final = WatermarkScope.ALL


def normalize_watermark_text(text: object) -> str:
    """Texto sin espacios en los extremos, o el error de dominio que corresponda.

    Solo se admiten caracteres Latin-1 imprimibles (español e inglés): son los que la fuente
    estándar Helvetica integrada dibuja sin incrustar nada.
    """
    if not isinstance(text, str) or not text.strip():
        raise WatermarkTextEmptyError
    clean = text.strip()
    if len(clean) > MAX_TEXT_LENGTH:
        raise WatermarkTextTooLongError(len(clean), MAX_TEXT_LENGTH)
    for char in clean:
        code = ord(char)
        if code < 32 or 127 <= code < 160 or code > 255:
            raise WatermarkTextUnsupportedError
    return clean


@dataclass(frozen=True)
class WatermarkOptions:
    """Opciones ya validadas: un valor inválido lanza un error de dominio al crearlas.

    ``range_text`` solo se usa con ``WatermarkScope.CUSTOM`` (su sintaxis y sus límites se
    comprueban al armar el plan, cuando se conoce el total de páginas).
    """

    text: str
    layout: WatermarkLayout = DEFAULT_LAYOUT
    opacity: int = DEFAULT_OPACITY
    size: WatermarkSize = DEFAULT_SIZE
    color: WatermarkColor = DEFAULT_COLOR
    scope: WatermarkScope = DEFAULT_SCOPE
    range_text: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "text", normalize_watermark_text(self.text))
        opacity = self.opacity
        if (
            not isinstance(opacity, int)
            or isinstance(opacity, bool)
            or not MIN_OPACITY <= opacity <= MAX_OPACITY
        ):
            raise InvalidOpacityError(opacity, MIN_OPACITY, MAX_OPACITY)
        if self.scope is WatermarkScope.CUSTOM and not (self.range_text or "").strip():
            raise EmptyRange


@dataclass(frozen=True)
class WatermarkPlan:
    options: WatermarkOptions
    pages: tuple[int, ...]  # índices base 0, nunca vacío


@dataclass(frozen=True)
class WatermarkResult:
    output_path: Path
    pages_marked: int
    total_pages: int

    def __post_init__(self) -> None:
        if self.pages_marked < 0 or self.total_pages < 0:
            raise ValueError("los conteos de páginas no pueden ser negativos")


@dataclass(frozen=True)
class WatermarkStamp:
    """Una copia del texto: centro en la página vista, tamaño de letra y ángulo antihorario."""

    center_x: float
    center_y: float
    font_size: float
    angle: float


def build_watermark_plan(options: WatermarkOptions, total_pages: int) -> WatermarkPlan:
    if not MIN_TOTAL_PAGES <= total_pages <= MAX_TOTAL_PAGES:
        raise InvalidTotalPages(total_pages)
    if options.scope is WatermarkScope.CUSTOM:
        pages = parse_page_ranges(options.range_text or "", total_pages)
    else:
        pages = list(range(total_pages))
    return WatermarkPlan(options, tuple(pages))


def _extent(text_width: float, text_height: float, angle: float) -> tuple[float, float]:
    """Ancho y alto del rectángulo que encierra al texto girado ``angle`` grados."""
    radians = math.radians(angle)
    cos, sin = abs(math.cos(radians)), abs(math.sin(radians))
    return text_width * cos + text_height * sin, text_width * sin + text_height * cos


def _centered_font_size(
    options: WatermarkOptions, page_width: float, page_height: float, width_per_pt: float, angle: float
) -> float:
    """Letra más grande (según el tamaño elegido) con la que el texto girado cabe en la página."""
    unit_w, unit_h = _extent(width_per_pt, _LINE_HEIGHT, angle)
    fit = min(page_width * _USABLE_FRACTION / unit_w, page_height * _USABLE_FRACTION / unit_h)
    fit = min(fit, _MAX_FONT_FRACTION * min(page_width, page_height))
    return max(fit * _CENTERED_SCALE[options.size], MIN_FONT_SIZE)


def layout_watermark(
    options: WatermarkOptions, page_width: float, page_height: float, width_per_pt: float
) -> tuple[WatermarkStamp, ...]:
    """Copias de la marca para una página de ``page_width`` x ``page_height`` puntos.

    ``width_per_pt`` es el ancho del texto con letra de 1 pt (lo mide el motor con la fuente
    real). Ninguna copia se sale de la página, salvo en páginas tan pequeñas que ni la letra
    mínima cabe. Nunca devuelve una tupla vacía.
    """
    if page_width <= 0 or page_height <= 0 or width_per_pt <= 0:
        raise ValueError("el tamaño de la página y del texto debe ser positivo")
    center = (page_width / 2, page_height / 2)
    if options.layout is WatermarkLayout.TILED:
        tiles = _tiles(options, page_width, page_height, width_per_pt)
        if tiles:
            return tiles
        angle = TILE_ANGLE
    else:
        angle = DIAGONAL_ANGLE if options.layout is WatermarkLayout.DIAGONAL else 0.0
    size = _centered_font_size(options, page_width, page_height, width_per_pt, angle)
    return (WatermarkStamp(center[0], center[1], size, angle),)


def _tiles(
    options: WatermarkOptions, page_width: float, page_height: float, width_per_pt: float
) -> tuple[WatermarkStamp, ...]:
    """Cuadrícula discreta de copias pequeñas, con las filas alternas desplazadas."""
    font = _TILE_TEXT_WIDTH[options.size] * page_width / width_per_pt
    font = max(MIN_FONT_SIZE, min(font, _TILE_MAX_FONT_FRACTION * min(page_width, page_height)))
    text_width, text_height = width_per_pt * font, _LINE_HEIGHT * font
    half_w, half_h = (value / 2 for value in _extent(text_width, text_height, TILE_ANGLE))
    columns = int(page_width // (text_width * _TILE_GAP_X))
    rows = int(page_height // (font * _TILE_GAP_Y))
    if columns < 1 or rows < 1:
        return ()
    cell_w, cell_h = page_width / columns, page_height / rows
    stamps: list[WatermarkStamp] = []
    for row in range(rows):
        shift = cell_w / 4 if row % 2 else -cell_w / 4  # filas alternas desplazadas, centradas
        for column in range(columns):
            x = (column + 0.5) * cell_w + shift
            y = (row + 0.5) * cell_h
            if half_w <= x <= page_width - half_w and half_h <= y <= page_height - half_h:
                stamps.append(WatermarkStamp(x, y, font, TILE_ANGLE))
    return tuple(stamps[:MAX_TILES])
