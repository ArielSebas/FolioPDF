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


class PrintPageSubset(Enum):
    """Qué páginas del conjunto elegido se imprimen: todas, solo impares o solo pares."""

    ALL = "ALL"
    ODD = "ODD"
    EVEN = "EVEN"


class PrintScale(Enum):
    """``FIT`` ajusta la página a la hoja; ``ACTUAL_SIZE`` la imprime a su tamaño físico (100 %)."""

    FIT = "FIT"
    ACTUAL_SIZE = "ACTUAL_SIZE"


class PrintDuplex(Enum):
    """Impresión por ambas caras: sin dúplex, volteo por el lado largo o por el corto."""

    NONE = "NONE"
    LONG_EDGE = "LONG_EDGE"
    SHORT_EDGE = "SHORT_EDGE"


class PagesPerSheet(int, Enum):
    """Páginas del documento por cada hoja de papel (N-up)."""

    ONE = 1
    TWO = 2
    FOUR = 4
    SIX = 6


NUP_GAP_RATIO: Final = 0.02
"""Separación entre celdas N-up como fracción del ancho del área imprimible."""


class PrintSettings(BaseModel):
    """Lo que la persona eligió imprimir: páginas (base 0, en orden), copias, orientación, color."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pages: tuple[int, ...] = Field(min_length=1)
    copies: int = Field(default=MIN_COPIES, ge=MIN_COPIES, le=MAX_COPIES)
    orientation: PrintOrientation = PrintOrientation.AUTO
    color: PrintColor = PrintColor.COLOR
    pages_per_sheet: PagesPerSheet = PagesPerSheet.ONE
    scale: PrintScale = PrintScale.FIT
    duplex: PrintDuplex = PrintDuplex.NONE
    page_subset: PrintPageSubset = PrintPageSubset.ALL

    @property
    def effective_scale(self) -> PrintScale:
        """Con varias páginas por hoja siempre se ajusta; el 100 % solo aplica con una."""
        if self.pages_per_sheet is not PagesPerSheet.ONE:
            return PrintScale.FIT
        return self.scale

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
    subset: PrintPageSubset = PrintPageSubset.ALL,
) -> tuple[int, ...]:
    """Índices (base 0, ascendentes y sin repetir) de las páginas a imprimir.

    ``current_page`` es base 1, como lo muestra la interfaz. Con ``CUSTOM`` se usa el mismo
    intérprete de rangos que el resto de la aplicación («1-3, 5»), de modo que cualquier
    secuencia es válida y los errores son los mismos (``FolioError``).
    """
    if total_pages < 1:
        raise InvalidPageInputError(max(total_pages, 0))
    if scope is PrintScope.ALL:
        pages: Sequence[int] = range(total_pages)
    elif scope is PrintScope.CURRENT:
        if not 1 <= current_page <= total_pages:
            raise InvalidPageInputError(total_pages)
        pages = (current_page - 1,)
    else:
        pages = parse_page_ranges(custom_text, total_pages)
    return filter_page_subset(pages, subset)


def filter_page_subset(pages: Sequence[int], subset: PrintPageSubset) -> tuple[int, ...]:
    """Conserva las páginas impares o pares según su número real (base 1). Puede quedar vacío."""
    if subset is PrintPageSubset.ODD:
        return tuple(page for page in pages if (page + 1) % 2 == 1)
    if subset is PrintPageSubset.EVEN:
        return tuple(page for page in pages if (page + 1) % 2 == 0)
    return tuple(pages)


def group_pages_into_sheets(
    pages: Sequence[int], pages_per_sheet: PagesPerSheet
) -> tuple[tuple[int, ...], ...]:
    """Agrupa las páginas, en orden, en hojas de hasta ``pages_per_sheet`` (la última puede ser parcial)."""
    size = pages_per_sheet.value
    return tuple(tuple(pages[start : start + size]) for start in range(0, len(pages), size))


def expand_sheet_copies(
    sheets: Sequence[tuple[int, ...]], copies: int
) -> tuple[tuple[int, ...], ...]:
    """Repite las hojas completas (intercaladas) cuando la impresora no hace copias por sí sola."""
    if not MIN_COPIES <= copies <= MAX_COPIES:
        raise UnexpectedError
    return tuple(sheets) * copies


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


def nup_grid(pages_per_sheet: PagesPerSheet, sheet_landscape: bool) -> tuple[int, int]:
    """``(columnas, filas)`` de la hoja con varias páginas."""
    if pages_per_sheet is PagesPerSheet.ONE:
        return 1, 1
    if pages_per_sheet is PagesPerSheet.TWO:
        return (2, 1) if sheet_landscape else (1, 2)
    if pages_per_sheet is PagesPerSheet.FOUR:
        return 2, 2
    return (3, 2) if sheet_landscape else (2, 3)


def sheet_is_landscape_for_nup(
    orientation: PrintOrientation,
    page_width: float,
    page_height: float,
    pages_per_sheet: PagesPerSheet,
) -> bool:
    """Orientación de la hoja. En ``AUTO``: con 1 o 4 páginas sigue a la página; con 2 o 6 gira la
    hoja al lado contrario (páginas verticales lado a lado, horizontales una sobre otra)."""
    if orientation is not PrintOrientation.AUTO:
        return orientation is PrintOrientation.LANDSCAPE
    page_landscape = is_landscape(page_width, page_height)
    if pages_per_sheet in (PagesPerSheet.TWO, PagesPerSheet.SIX):
        return not page_landscape
    return page_landscape


def nup_gap(area_width: float, pages_per_sheet: PagesPerSheet) -> float:
    """Separación entre celdas, proporcional al ancho del área (0 con una sola página)."""
    if pages_per_sheet is PagesPerSheet.ONE:
        return 0.0
    return max(area_width, 0.0) * NUP_GAP_RATIO


def nup_cell_rects(
    area_width: float, area_height: float, cols: int, rows: int, gap: float = 0.0
) -> tuple[tuple[float, float, float, float], ...]:
    """Celdas ``(x, y, ancho, alto)`` de izquierda a derecha y de arriba abajo, separadas por ``gap``."""
    if area_width <= 0 or area_height <= 0 or cols < 1 or rows < 1 or gap < 0:
        raise UnexpectedError
    cell_w = (area_width - gap * (cols - 1)) / cols
    cell_h = (area_height - gap * (rows - 1)) / rows
    if cell_w <= 0 or cell_h <= 0:
        raise UnexpectedError
    return tuple(
        (col * (cell_w + gap), row * (cell_h + gap), cell_w, cell_h)
        for row in range(rows)
        for col in range(cols)
    )


def actual_size_centered(
    page_width_pt: float, page_height_pt: float, area_width_pt: float, area_height_pt: float
) -> tuple[float, float, float, float]:
    """Página a tamaño físico (sin escalar) centrada en el área; ``x`` o ``y`` negativos si no cabe."""
    if page_width_pt <= 0 or page_height_pt <= 0 or area_width_pt <= 0 or area_height_pt <= 0:
        raise UnexpectedError
    return (
        (area_width_pt - page_width_pt) / 2,
        (area_height_pt - page_height_pt) / 2,
        page_width_pt,
        page_height_pt,
    )


def safe_nup_cell_dpi(
    device_dpi: int,
    page_width_pt: float,
    page_height_pt: float,
    cell_width_pt: float,
    cell_height_pt: float,
    pages_per_sheet: PagesPerSheet,
    max_sheet_pixels: int = MAX_PRINT_PIXELS,
) -> int:
    """DPI de renderizado de una página dentro de una celda N-up.

    La página se reduce para caber en la celda, así que basta una resolución proporcional a esa
    reducción. Entre 72 y 300, y el tope de píxeles de la hoja se reparte entre sus páginas.
    """
    if (
        page_width_pt <= 0
        or page_height_pt <= 0
        or cell_width_pt <= 0
        or cell_height_pt <= 0
        or max_sheet_pixels < 1
    ):
        raise UnexpectedError
    shrink = min(cell_width_pt / page_width_pt, cell_height_pt / page_height_pt, 1.0)
    target = max(1, round(device_dpi * shrink))
    per_page = max(1, max_sheet_pixels // pages_per_sheet.value)
    return safe_print_dpi(target, page_width_pt, page_height_pt, per_page)