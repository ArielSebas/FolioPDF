"""Lo que la persona eligió en el diálogo de opciones de PDF a EPUB."""
from __future__ import annotations

from dataclasses import dataclass

from domain.ocr_selection import OcrMode
from domain.pdf_to_epub import PdfToEpubOptions


@dataclass(frozen=True)
class EpubChoice:
    """``range_text=None`` convierte todo el documento.

    ``skip_ocr_pages`` son índices base 0 de páginas escaneadas que no reciben OCR y, por tanto,
    no aportan texto al libro. ``options`` lleva capítulos, título y autor (``None`` = automático).
    """

    mode: OcrMode
    range_text: str | None = None
    skip_ocr_pages: frozenset[int] = frozenset()
    options: PdfToEpubOptions = PdfToEpubOptions()