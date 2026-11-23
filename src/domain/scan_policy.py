"""Clasificación determinista de páginas (TEXT, SCANNED, EMPTY). Módulo puro."""

from __future__ import annotations

import unicodedata
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from domain.config import DEFAULT_TEXT_THRESHOLD
from domain.errors import InvalidMetricsError, InvalidThresholdError

__all__ = [
    "DEFAULT_TEXT_THRESHOLD",
    "PageClass",
    "PageMetrics",
    "ScanDetectionPolicy",
    "count_non_blank",
]

# Espacios Unicode (Zs, Zl, Zp) y caracteres de control (Cc, incluye tabulación y saltos).
_EXCLUDED_CATEGORIES = frozenset({"Zs", "Zl", "Zp", "Cc"})


class PageClass(StrEnum):
    TEXT = "TEXT"
    SCANNED = "SCANNED"
    EMPTY = "EMPTY"


def count_non_blank(text: str) -> int:
    """Cuenta los caracteres que no son espacio en blanco Unicode ni control (categoría Cc)."""
    return sum(1 for char in text if unicodedata.category(char) not in _EXCLUDED_CATEGORIES)


class PageMetrics(BaseModel):
    """Métricas de una página. Un valor negativo lanza ``InvalidMetricsError``."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    non_blank_chars: int
    raster_images: int

    @model_validator(mode="after")
    def _reject_negative_values(self) -> Self:
        for metric, value in (
            ("non_blank_chars", self.non_blank_chars),
            ("raster_images", self.raster_images),
        ):
            if value < 0:
                raise InvalidMetricsError(metric, value)
        return self


class ScanDetectionPolicy:
    """Política determinista: sin estado mutable, sin E/S, sin PyMuPDF."""

    def __init__(self, text_threshold: int = DEFAULT_TEXT_THRESHOLD) -> None:
        if text_threshold < 0:
            raise InvalidThresholdError(text_threshold)
        self._text_threshold = text_threshold

    @property
    def text_threshold(self) -> int:
        return self._text_threshold

    def classify(self, metrics: PageMetrics) -> PageClass:
        """TEXT si ``chars >= umbral``; si no SCANNED si hay ≥ 1 imagen; si no EMPTY."""
        if metrics.non_blank_chars >= self._text_threshold:
            return PageClass.TEXT
        if metrics.raster_images >= 1:
            return PageClass.SCANNED
        return PageClass.EMPTY
