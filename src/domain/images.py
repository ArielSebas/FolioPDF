"""Opciones de exportación a imágenes, nombres de archivo y límite de píxeles. Módulo puro."""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from domain.config import DEFAULT_MAX_IMAGE_SIDE_PX
from domain.errors import (
    ImageTooLargeDpiError,
    InvalidJpgQualityError,
    InvalidTotalPages,
    PageOutOfBounds,
    PageTooLargeError,
)

DEFAULT_JPG_QUALITY = 85
MIN_JPG_QUALITY = 1
MAX_JPG_QUALITY = 100
MIN_FILE_NAME_DIGITS = 3
POINTS_PER_INCH = 72


class ImageFormat(StrEnum):
    """El valor es la extensión del archivo, sin punto."""

    PNG = "png"
    JPG = "jpg"


class ImageQuality(StrEnum):
    SCREEN_96 = "SCREEN_96"
    STANDARD_150 = "STANDARD_150"
    HIGH_300 = "HIGH_300"

    @property
    def dpi(self) -> int:
        return _DPI_BY_QUALITY[self]


_DPI_BY_QUALITY = {
    ImageQuality.SCREEN_96: 96,
    ImageQuality.STANDARD_150: 150,
    ImageQuality.HIGH_300: 300,
}


class ImageExportOptions(BaseModel):
    """Opciones de exportación. Una calidad JPG que no sea un entero de 1 a 100 se rechaza."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format: ImageFormat = ImageFormat.PNG
    quality: ImageQuality = ImageQuality.STANDARD_150
    jpg_quality: int = DEFAULT_JPG_QUALITY
    max_side_px: int = Field(default=DEFAULT_MAX_IMAGE_SIDE_PX, gt=0)

    @field_validator("jpg_quality", mode="before")
    @classmethod
    def _jpg_quality_is_an_integer_in_range(cls, value: Any) -> int:
        if type(value) is not int or not MIN_JPG_QUALITY <= value <= MAX_JPG_QUALITY:
            raise InvalidJpgQualityError(value, MIN_JPG_QUALITY, MAX_JPG_QUALITY)
        return value

    @property
    def dpi(self) -> int:
        return self.quality.dpi


def page_file_name(stem: str, page_number: int, total_pages: int, image_format: ImageFormat) -> str:
    """``<stem>_<NNN>.<ext>`` con ``max(3, len(str(total_pages)))`` dígitos.

    ``page_number`` es base 1. El relleno con ceros hace que el orden alfabético de los
    nombres coincida con el orden de las páginas.
    """
    if total_pages < 1:
        raise InvalidTotalPages(total_pages)
    if not 1 <= page_number <= total_pages:
        raise PageOutOfBounds(page_number, total_pages)
    width = max(MIN_FILE_NAME_DIGITS, len(str(total_pages)))
    return f"{stem}_{page_number:0{width}d}.{image_format.value}"


def image_pixel_size(width_pt: float, height_pt: float, dpi: int) -> tuple[int, int]:
    """Tamaño en píxeles de una página de ``width_pt`` x ``height_pt`` puntos a ``dpi``.

    Se redondea hacia arriba, como hace un renderizador al cubrir la página completa.
    """
    if not (math.isfinite(width_pt) and math.isfinite(height_pt)) or width_pt <= 0 or height_pt <= 0:
        raise ValueError("Las dimensiones de la página deben ser finitas y mayores que 0")
    if dpi <= 0:
        raise ValueError(f"DPI inválido: {dpi}")
    scale = dpi / POINTS_PER_INCH
    return math.ceil(width_pt * scale), math.ceil(height_pt * scale)


def check_pixel_limit(width_pt: float, height_pt: float, dpi: int, max_side_px: int) -> None:
    """Lanza ``ImageTooLargeDpiError`` si el ancho o el alto en píxeles superan el límite.

    Debe llamarse antes de crear ningún archivo. El valor exacto del límite se acepta.
    """
    width_px, height_px = image_pixel_size(width_pt, height_pt, dpi)
    if width_px > max_side_px or height_px > max_side_px:
        raise ImageTooLargeDpiError()

def check_render_limit(
    width_pt: float, height_pt: float, scale: float, max_pixels: int, page_number: int
) -> None:
    """Lanza ``PageTooLargeError`` si renderizar la página a ``scale`` (píxeles por punto)
    superaría ``max_pixels``. Debe llamarse antes de reservar memoria para la imagen.

    ``page_number`` es base 1. Dimensiones no finitas también se rechazan.
    """
    if not (math.isfinite(width_pt) and math.isfinite(height_pt) and math.isfinite(scale)):
        raise PageTooLargeError(page_number)
    pixels = math.ceil(width_pt * scale) * math.ceil(height_pt * scale)
    if pixels > max_pixels:
        raise PageTooLargeError(page_number)
