"""Compresión de PDF: niveles, perfiles de calidad y resultado. Módulo puro.

Los niveles solo describen *cuánto* se reducen las imágenes incrustadas; la limpieza
estructural (objetos huérfanos, flujos comprimidos) es igual en los tres. Ningún nivel
rasteriza páginas: el texto, los enlaces y el índice siempre se conservan.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from domain.errors import InvalidCompressionLevelError, InvalidCompressionStrengthError

RESAMPLE_TOLERANCE = 1.1
"""Una imagen solo se reduce si su DPI efectivo supera el objetivo en más de este factor."""

MIN_JPEG_QUALITY = 1
MAX_JPEG_QUALITY = 95


class CompressionLevel(StrEnum):
    """Los tres niveles ofrecidos a la persona. El texto visible vive en la interfaz."""

    LOW = "LOW"  # Ligera: máxima calidad
    MEDIUM = "MEDIUM"  # Equilibrada: recomendada
    HIGH = "HIGH"  # Máxima: menor peso


DEFAULT_COMPRESSION_LEVEL = CompressionLevel.MEDIUM


@dataclass(frozen=True)
class CompressionProfile:
    """Parámetros de recompresión de imágenes de un nivel.

    ``target_dpi``: resolución efectiva máxima que se conserva. ``jpeg_quality``: calidad al
    volver a codificar. ``recompress_within_dpi``: si también se recodifican las imágenes que
    ya están por debajo de ``target_dpi`` (sin cambiar su tamaño en píxeles).
    ``aggressive_images``: modo forzado de la opción personalizada; también se recomprimen
    gráficos planos y se convierten imágenes indexadas o CMYK a RGB. ``level`` es ``None`` en
    los perfiles personalizados.
    """

    level: CompressionLevel | None
    target_dpi: int
    jpeg_quality: int
    recompress_within_dpi: bool
    aggressive_images: bool = False

    def __post_init__(self) -> None:
        if self.target_dpi < 1:
            raise ValueError(f"target_dpi debe ser >= 1: {self.target_dpi}")
        if not MIN_JPEG_QUALITY <= self.jpeg_quality <= MAX_JPEG_QUALITY:
            raise ValueError(f"jpeg_quality fuera de rango: {self.jpeg_quality}")


_PROFILES: dict[CompressionLevel, CompressionProfile] = {
    CompressionLevel.LOW: CompressionProfile(CompressionLevel.LOW, 300, 90, False),
    CompressionLevel.MEDIUM: CompressionProfile(CompressionLevel.MEDIUM, 150, 78, True),
    CompressionLevel.HIGH: CompressionProfile(CompressionLevel.HIGH, 100, 58, True),
}


def profile_for(level: CompressionLevel) -> CompressionProfile:
    return _PROFILES[level]


# --- Compresión personalizada (deslizador de intensidad) ---------------------------------

MIN_CUSTOM_STRENGTH = 1
MAX_CUSTOM_STRENGTH = 100
DEFAULT_CUSTOM_STRENGTH = 75
AGGRESSIVE_FROM_STRENGTH = 60
HIGH_RISK_FROM_STRENGTH = 85
_CUSTOM_DPI_SOFT, _CUSTOM_DPI_EXTREME = 220, 72
_CUSTOM_QUALITY_SOFT, _CUSTOM_QUALITY_EXTREME = 85, 25


@dataclass(frozen=True)
class CustomSettings:
    """Parámetros derivados de la intensidad del deslizador."""

    max_dpi: int
    jpeg_quality: int
    aggressive_images: bool
    is_high_risk: bool


def parse_custom_strength(value: object) -> int:
    """Intensidad válida: entero (no booleano) entre 1 y 100; otra cosa se rechaza."""
    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and MIN_CUSTOM_STRENGTH <= value <= MAX_CUSTOM_STRENGTH
    ):
        return value
    raise InvalidCompressionStrengthError(value)


def map_custom_strength(strength: object) -> CustomSettings:
    """Función pura: intensidad 1..100 -> ``(max_dpi, jpeg_quality, aggressive_images,
    is_high_risk)``. Al subir la intensidad bajan el DPI (220 a 72) y la calidad JPEG (85 a
    25) de forma lineal y monótona. El modo agresivo empieza en 60 y el riesgo alto en 85."""
    value = parse_custom_strength(strength)
    fraction = (value - MIN_CUSTOM_STRENGTH) / (MAX_CUSTOM_STRENGTH - MIN_CUSTOM_STRENGTH)
    dpi = round(_CUSTOM_DPI_SOFT + (_CUSTOM_DPI_EXTREME - _CUSTOM_DPI_SOFT) * fraction)
    quality = round(
        _CUSTOM_QUALITY_SOFT + (_CUSTOM_QUALITY_EXTREME - _CUSTOM_QUALITY_SOFT) * fraction
    )
    return CustomSettings(
        max_dpi=dpi,
        jpeg_quality=quality,
        aggressive_images=value >= AGGRESSIVE_FROM_STRENGTH,
        is_high_risk=value >= HIGH_RISK_FROM_STRENGTH,
    )


def custom_profile(strength: object) -> CompressionProfile:
    settings = map_custom_strength(strength)
    return CompressionProfile(
        level=None,
        target_dpi=settings.max_dpi,
        jpeg_quality=settings.jpeg_quality,
        recompress_within_dpi=True,
        aggressive_images=settings.aggressive_images,
    )


def resolve_choice(
    level: object, custom_strength: object | None = None
) -> tuple[CompressionLevel, int | None]:
    """Valida lo elegido. Con intensidad personalizada el nivel se ignora (queda el
    predeterminado); sin ella se valida el nivel. Devuelve ``(nivel, intensidad o None)``."""
    if custom_strength is not None:
        return DEFAULT_COMPRESSION_LEVEL, parse_custom_strength(custom_strength)
    return parse_compression_level(level), None


def resolve_profile(
    level: CompressionLevel, custom_strength: object | None = None
) -> CompressionProfile:
    """Perfil a aplicar: el personalizado si se indicó una intensidad, si no el del nivel."""
    if custom_strength is not None:
        return custom_profile(custom_strength)
    return profile_for(level)


def parse_compression_level(value: object) -> CompressionLevel:
    """Acepta un ``CompressionLevel`` o su nombre (``"MEDIUM"``); cualquier otra cosa se rechaza."""
    if isinstance(value, CompressionLevel):
        return value
    if isinstance(value, str):
        try:
            return CompressionLevel(value)
        except ValueError:
            pass
    raise InvalidCompressionLevelError(value)


def plan_image_scale(profile: CompressionProfile, effective_dpi: float | None) -> float:
    """Factor de escala (0 < factor <= 1) para una imagen con ese DPI efectivo.

    Nunca agranda: con DPI desconocido, no positivo o dentro de la tolerancia devuelve 1.0.
    """
    if effective_dpi is None or effective_dpi <= 0:
        return 1.0
    if effective_dpi <= profile.target_dpi * RESAMPLE_TOLERANCE:
        return 1.0
    return profile.target_dpi / effective_dpi


def reduction_percent(original_bytes: int, final_bytes: int) -> float:
    """Porcentaje (0 a 100) que se ahorró. ``0.0`` si no bajó o si el original pesa 0."""
    if original_bytes < 0 or final_bytes < 0:
        raise ValueError("los tamaños no pueden ser negativos")
    if original_bytes == 0 or final_bytes >= original_bytes:
        return 0.0
    return (original_bytes - final_bytes) * 100.0 / original_bytes


AUTO_ESTIMATE_MAX_BYTES = 25 * 1024 * 1024
"""Hasta este tamaño el peso estimado se calcula solo; con PDFs mayores, bajo demanda."""


@dataclass(frozen=True)
class CompressionEstimate:
    """Peso que tendría el PDF con la opción elegida, medido comprimiendo de verdad.
    No contiene rutas."""

    original_bytes: int
    estimated_bytes: int

    def __post_init__(self) -> None:
        if self.original_bytes < 0 or self.estimated_bytes < 0:
            raise ValueError("los tamaños no pueden ser negativos")

    @property
    def saved_bytes(self) -> int:
        return max(0, self.original_bytes - self.estimated_bytes)

    @property
    def reduction_percent(self) -> float:
        return reduction_percent(self.original_bytes, self.estimated_bytes)

    @property
    def reduced(self) -> bool:
        return self.estimated_bytes < self.original_bytes


@dataclass(frozen=True)
class CompressionResult:
    """Resultado de comprimir un PDF. Si no hubo ahorro, ``final_bytes`` es el del original
    (se entrega una copia) y ``was_reduced`` es ``False``."""

    output_path: Path
    original_bytes: int
    final_bytes: int
    pages_processed: int

    def __post_init__(self) -> None:
        if self.original_bytes < 0 or self.final_bytes < 0:
            raise ValueError("los tamaños no pueden ser negativos")
        if self.pages_processed < 0:
            raise ValueError("pages_processed no puede ser negativo")

    @property
    def bytes_saved(self) -> int:
        return max(0, self.original_bytes - self.final_bytes)

    @property
    def reduction_percent(self) -> float:
        return reduction_percent(self.original_bytes, self.final_bytes)

    @property
    def was_reduced(self) -> bool:
        return self.final_bytes < self.original_bytes
