"""Reglas puras de impresión: páginas, copias, orientación, color, resolución y ajuste a la hoja.

Sin Qt ni PyMuPDF: se prueban de forma instantánea y determinista.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from enum import Enum
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, field_validator

from domain.errors import InvalidPageInputError, UnexpectedError
from domain.page_range import parse_page_ranges

MAX_PRINT_DPI: Final = 300
"""Tope de resolución de renderizado: una impresora virtual de 600-1200 DPI no multiplica la RAM."""
MIN_PRINT_DPI: Final = 72
MAX_PRINT_PIXELS: Final = 40_000_000
"""Tope de píxeles por página renderizada (~120 MB en RGB). Una A3 a 300 DPI son ~17 millones."""
PREVIEW_DPI: Final = 120
"""Resolución ligera de la vista previa del diálogo de impresión."""
MIN_COPIES: Final = 1
MAX_COPIES: Final = 99
_ABSOLUTE_MIN_DPI: Final = 20  # solo para páginas gigantes; evita DPI 0
POINTS_PER_INCH: Final = 72
ZOOM_UNITS_PER_ONE: Final = 10_000  # igual que el motor: 10000 = 100 % (72 DPI)


class PrintScope(Enum):
    """Qué páginas pidió la persona en el diálogo de impresión."""

    ALL = "ALL"
    CURRENT = "CURRENT"
    CUSTOM = "CUSTOM"


class PrintOrientation(Enum):
    """``AUTO`` elige la orientación de la hoja según cada página."""

    AUTO = "AUTO"
    PORTRAIT = "PORTRAIT"
    LANDSCAPE = "LANDSCAPE"


class PrintColor(Enum):
    COLOR = "COLOR"
    GRAYSCALE = "GRAYSCALE"


class PrintSettings(BaseModel):
    """Lo que la persona eligió imprimir: páginas (base 0, en orden), copias, orientación, color."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pages: tuple[int, ...] = Field(min_length=1)
    copies: int = Field(default=MIN_COPIES, ge=MIN_COPIES, le=MAX_COPIES)
    orientation: PrintOrientation = PrintOrientation.AUTO
    color: PrintColor = PrintColor.COLOR

    @field_validator("pages")
    @classmethod
    def _pages_not_negative(cls, pages: tuple[int, ...]) -> tuple[int, ...]:
        if any(page < 0 for page in pages):
            raise ValueError("las páginas empiezan en 0")
        return pages


def resolve_print_pages(
    scope: PrintScope,
    total_pages: int,
    current_page: int,
    custom_text: str = "",
) -> tuple[int, ...]:
    """Índices (base 0, ascendentes y sin repetir) de las páginas a imprimir.

    ``current_page`` es base 1, como lo muestra la interfaz. Con ``CUSTOM`` se usa el mismo
    intérprete de rangos que el resto de la aplicación («1-3, 5»), de modo que cualquier
    secuencia es válida y los errores son los mismos (``FolioError``).
    """
    if total_pages < 1:
        raise InvalidPageInputError(max(total_pages, 0))
    if scope is PrintScope.ALL:
        return tuple(range(total_pages))
    if scope is PrintScope.CURRENT:
        if not 1 <= current_page <= total_pages:
            raise InvalidPageInputError(total_pages)
        return (current_page - 1,)
    return tuple(parse_page_ranges(custom_text, total_pages))


def expand_copies(pages: Sequence[int], copies: int) -> tuple[int, ...]:
    """Secuencia completa cuando la impresora no hace copias por sí sola (intercaladas: 1,2,1,2)."""
    if not MIN_COPIES <= copies <= MAX_COPIES:
        raise UnexpectedError
    return tuple(pages) * copies


def safe_print_dpi(
    device_dpi: int,
    width_pt: float,
    height_pt: float,
    max_pixels: int = MAX_PRINT_PIXELS,
) -> int:
    """DPI de renderizado: la resolución de la impresora, entre 72 y 300 y sin pasar de
    ``max_pixels`` para esa página (una hoja enorme baja más la resolución)."""
    if width_pt <= 0 or height_pt <= 0 or max_pixels < 1:
        raise UnexpectedError
    dpi = min(max(device_dpi, MIN_PRINT_DPI), MAX_PRINT_DPI)
    page_inches_sq = (width_pt / POINTS_PER_INCH) * (height_pt / POINTS_PER_INCH)
    if page_inches_sq * dpi * dpi > max_pixels:
        dpi = int(math.sqrt(max_pixels / page_inches_sq))
    return max(_ABSOLUTE_MIN_DPI, min(dpi, MAX_PRINT_DPI))


def zoom_key_for_dpi(dpi: int) -> int:
    """``zoom_key`` del motor PDF que equivale a renderizar a ``dpi``."""
    if dpi <= 0:
        raise UnexpectedError
    return max(1, round(dpi / POINTS_PER_INCH * ZOOM_UNITS_PER_ONE))


def displayed_size_pt(width_pt: float, height_pt: float, preview_angle: int) -> tuple[float, float]:
    """Tamaño de la página tal como se ve, con el giro de vista previa (90/270 intercambian)."""
    if preview_angle % 360 in (90, 270):
        return height_pt, width_pt
    return width_pt, height_pt


def is_landscape(width: float, height: float) -> bool:
    return width > height


def sheet_is_landscape(orientation: PrintOrientation, width: float, height: float) -> bool:
    """Si la hoja va horizontal: la elegida, o la que pide la forma de la página en ``AUTO``."""
    if orientation is PrintOrientation.LANDSCAPE:
        return True
    if orientation is PrintOrientation.PORTRAIT:
        return False
    return is_landscape(width, height)


def fit_centered(
    width: float, height: float, area_width: float, area_height: float
) -> tuple[float, float, float, float]:
    """Rectángulo ``(x, y, ancho, alto)`` que cabe en el área, conserva la proporción y queda
    centrado (puede ampliar o reducir: la hoja se aprovecha sin recortar nada)."""
    if width <= 0 or height <= 0 or area_width <= 0 or area_height <= 0:
        raise UnexpectedError
    scale = min(area_width / width, area_height / height)
    out_w, out_h = width * scale, height * scale
    return (area_width - out_w) / 2, (area_height - out_h) / 2, out_w, out_h
