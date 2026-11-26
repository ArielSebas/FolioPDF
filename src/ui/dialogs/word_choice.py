"""Lo que la persona decide en el diálogo de PDF a Word."""
from __future__ import annotations

from dataclasses import dataclass

from domain.ocr_selection import OcrMode


@dataclass(frozen=True)
class WordChoice:
    """``range_text=None`` convierte todo el documento.

    ``keep_as_image`` son índices base 0 de páginas escaneadas que quedan como imagen en el
    Word, sin pasarles OCR.
    """

    mode: OcrMode
    range_text: str | None = None
    keep_as_image: frozenset[int] = frozenset()
