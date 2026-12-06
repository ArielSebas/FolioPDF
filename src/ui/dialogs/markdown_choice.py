"""Lo que la persona eligió en el diálogo de opciones de PDF a Markdown."""
from __future__ import annotations

from dataclasses import dataclass

from domain.ocr_selection import OcrMode


@dataclass(frozen=True)
class MarkdownChoice:
    """``range_text=None`` convierte todo el documento.

    ``skip_ocr_pages`` son índices base 0 de páginas escaneadas que no reciben OCR y, por tanto,
    no aportan texto al archivo.
    """

    mode: OcrMode
    range_text: str | None = None
    skip_ocr_pages: frozenset[int] = frozenset()
    include_page_breaks: bool = False
