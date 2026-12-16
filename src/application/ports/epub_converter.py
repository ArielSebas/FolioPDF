"""Puerto del conversor PDF a EPUB."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Final, Protocol

from application.cancellation import CancellationToken
from application.ports.markdown_converter import markdown_progress_units
from application.progress import ProgressCallback
from domain.pdf_to_epub import PdfToEpubOptions

EPUB_PACKAGE_UNITS: Final = 2
"""Unidades que se suman a las del Markdown: preparar los capítulos y empaquetar el libro."""


def epub_progress_units(page_count: int) -> int:
    """Unidades de progreso que informa ``convert``: las del Markdown del PDF más
    ``EPUB_PACKAGE_UNITS`` para generar los capítulos y crear el archivo EPUB."""
    return markdown_progress_units(page_count) + EPUB_PACKAGE_UNITS


class EpubConverterPort(Protocol):
    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        options: PdfToEpubOptions,
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        """Escribe en ``dest`` el EPUB 3 de ``page_indices`` (índices base 0 de ``source_pdf``).
        ``ocr_pages`` son índices de ``source_pdf`` cuyo texto viene de OCR: no se infieren
        encabezados en ellas. Informa ``epub_progress_units(n)`` unidades en total.
        """
        ...