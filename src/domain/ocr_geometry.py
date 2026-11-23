"""Geometría de cajas de OCR: conversión entre píxeles y puntos PDF. Módulo puro."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

POINTS_PER_INCH = 72
SUPPORTED_DPI = frozenset({96, 150, 300})


class BoundingBox(BaseModel):
    """Caja con origen arriba a la izquierda. Las unidades dependen de quien la use."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    left: float
    top: float
    right: float
    bottom: float


def _check_dpi(dpi: int) -> None:
    if dpi not in SUPPORTED_DPI:
        raise ValueError(f"DPI no soportado: {dpi}")


def px_to_pt(box: BoundingBox, dpi: int) -> BoundingBox:
    """Convierte una caja en píxeles a la resolución ``dpi`` en puntos PDF (1/72 pulgada)."""
    _check_dpi(dpi)
    scale = POINTS_PER_INCH / dpi
    return BoundingBox(
        left=box.left * scale,
        top=box.top * scale,
        right=box.right * scale,
        bottom=box.bottom * scale,
    )


def pt_to_px(box: BoundingBox, dpi: int) -> BoundingBox:
    """Convierte una caja en puntos PDF a píxeles a la resolución ``dpi``."""
    _check_dpi(dpi)
    scale = dpi / POINTS_PER_INCH
    return BoundingBox(
        left=box.left * scale,
        top=box.top * scale,
        right=box.right * scale,
        bottom=box.bottom * scale,
    )
