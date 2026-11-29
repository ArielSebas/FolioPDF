"""Lo que la persona eligió en el diálogo «Comprimir PDF»."""
from __future__ import annotations

from dataclasses import dataclass

from domain.compression import DEFAULT_COMPRESSION_LEVEL, CompressionLevel


@dataclass(frozen=True)
class CompressChoice:
    """``custom_strength`` (1 a 100) solo se indica con la opción personalizada; entonces
    ``level`` es un valor nominal que el caso de uso ignora."""

    level: CompressionLevel = DEFAULT_COMPRESSION_LEVEL
    custom_strength: int | None = None
