"""Puerto del conversor PDF a Markdown."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken
from application.progress import ProgressCallback
from domain.markdown import MarkdownOptions


def markdown_progress_units(page_count: int) -> int:
    """Unidades de progreso que informa ``convert``: una por página y una para guardar el archivo."""
    return max(page_count, 1) + 1


class MarkdownConverterPort(Protocol):
    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        options: MarkdownOptions,
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        """Escribe en ``dest`` el Markdown de ``page_indices`` (índices base 0 de ``source_pdf``).

        ``ocr_pages`` son índices de ``source_pdf`` cuyo texto viene de OCR: no se infieren
        encabezados en ellas. Informa ``markdown_progress_units(n)`` unidades en total.
        """
        ...
