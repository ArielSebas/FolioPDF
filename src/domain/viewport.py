"""Visor: disposición de páginas, ventana de renderizado y zoom. Módulo puro.

El zoom se expresa en centésimas de porcentaje (100 % == 10_000). A 100 %, un punto PDF mide
un píxel (72 DPI); el adaptador que renderiza decide cualquier escala adicional de pantalla.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass, field
from itertools import accumulate

from pydantic import BaseModel, ConfigDict, Field

from domain.config import ZoomConfig

CENTI_PERCENT_PER_UNIT = 10_000


class ZoomLevel(BaseModel):
    """Nivel de zoom en centésimas de porcentaje. Inmutable y hashable."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    centi_percent: int = Field(gt=0)

    @property
    def scale(self) -> float:
        """Factor de escala: 1.0 a 100 %."""
        return self.centi_percent / CENTI_PERCENT_PER_UNIT


@dataclass(frozen=True)
class PageLayout:
    """Alturas de página en píxeles (al zoom actual) apiladas con un espacio fijo entre ellas."""

    page_heights_px: tuple[int, ...]
    gap_px: int = 0
    tops: tuple[int, ...] = field(init=False, repr=False)
    total_height_px: int = field(init=False)

    def __post_init__(self) -> None:
        if not self.page_heights_px:
            raise ValueError("El documento debe tener al menos una página")
        if any(height < 1 for height in self.page_heights_px) or self.gap_px < 0:
            raise ValueError("Las alturas deben ser >= 1 y el espacio >= 0")
        steps = [height + self.gap_px for height in self.page_heights_px]
        tops = (0, *accumulate(steps[:-1]))
        object.__setattr__(self, "tops", tops)
        object.__setattr__(self, "total_height_px", tops[-1] + self.page_heights_px[-1])

    def visible_range(self, scroll_y: int, viewport_height: int) -> tuple[int, int]:
        """Primera y última página (base 0, inclusive) que tocan ``[scroll_y, scroll_y + alto)``.

        El desplazamiento se limita al contenido; un espacio entre páginas pertenece a la
        página anterior.
        """
        if viewport_height < 1:
            raise ValueError("viewport_height debe ser >= 1")
        top = min(max(scroll_y, 0), self.total_height_px - 1)
        bottom = min(top + viewport_height - 1, self.total_height_px - 1)
        return bisect_right(self.tops, top) - 1, bisect_right(self.tops, bottom) - 1


def visible_window(
    first_visible: int, last_visible: int, total_pages: int, buffer: int
) -> range:
    """Páginas a renderizar: las visibles más ``buffer`` antes y después, dentro del documento.

    Devuelve ``range(max(0, a - B), min(total - 1, b + B) + 1)``.
    """
    if total_pages < 1:
        raise ValueError(f"total_pages debe ser >= 1: {total_pages}")
    if buffer < 0:
        raise ValueError(f"buffer no puede ser negativo: {buffer}")
    if not 0 <= first_visible <= last_visible < total_pages:
        raise ValueError(
            f"Rango visible inválido: {first_visible}..{last_visible} con {total_pages} páginas"
        )
    return range(max(0, first_visible - buffer), min(total_pages - 1, last_visible + buffer) + 1)


def clamp_zoom(value: ZoomLevel, cfg: ZoomConfig) -> ZoomLevel:
    """Limita el zoom al rango ``[min, max]`` de la configuración."""
    clamped = min(max(value.centi_percent, cfg.min_centi_percent), cfg.max_centi_percent)
    return value if clamped == value.centi_percent else ZoomLevel(centi_percent=clamped)


def step_zoom(value: ZoomLevel, cfg: ZoomConfig, steps: int) -> ZoomLevel:
    """Suma ``steps`` pasos de zoom (negativos reducen) sin salir de ``[min, max]``."""
    target = max(1, value.centi_percent + steps * cfg.step_centi_percent)
    return clamp_zoom(ZoomLevel(centi_percent=target), cfg)


def zoom_in(value: ZoomLevel, cfg: ZoomConfig) -> ZoomLevel:
    return step_zoom(value, cfg, 1)


def zoom_out(value: ZoomLevel, cfg: ZoomConfig) -> ZoomLevel:
    return step_zoom(value, cfg, -1)


def fit_width_zoom(page_width_pt: float, available_px: int, cfg: ZoomConfig) -> ZoomLevel:
    """Zoom con el que el ancho de la página (en puntos) iguala el ancho disponible en píxeles.

    El resultado se redondea a la centésima de porcentaje más cercana y se limita a
    ``[min, max]``. Sin saturar, el ancho resultante difiere del disponible en menos de
    1 píxel para páginas de hasta 14 400 puntos (el máximo de PDF).
    """
    if not math.isfinite(page_width_pt) or page_width_pt <= 0:
        raise ValueError(f"Ancho de página inválido: {page_width_pt}")
    if available_px < 1:
        raise ValueError(f"Ancho disponible inválido: {available_px}")
    raw = round(available_px / page_width_pt * CENTI_PERCENT_PER_UNIT)
    return clamp_zoom(ZoomLevel(centi_percent=max(1, raw)), cfg)
