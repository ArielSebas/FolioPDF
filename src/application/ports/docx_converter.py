"""Puerto del conversor PDF a Word."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken
from application.progress import ProgressCallback


def docx_progress_units(page_count: int) -> int:
    """Unidades de progreso que informa ``convert`` para ``page_count`` páginas únicas.

    Una unidad para analizar el documento, una por página al analizarla, una por página al
    generar el Word y una para guardar el archivo.
    """
    return 2 * page_count + 2


class DocxConverterPort(Protocol):
    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        """Convierte ``page_indices`` (índices base 0 de ``source_pdf``) a un único ``.docx``.

        ``ocr_pages`` son índices de ``source_pdf``, los mismos que ``page_indices`` y no
        posiciones dentro del rango, cuyo texto viene de OCR palabra por palabra. El conversor
        puede aplicarles ajustes más conservadores. Los que no estén en ``page_indices`` se
        ignoran.

        Informa ``docx_progress_units(n)`` unidades en total, con ``n`` páginas únicas.
        """
        ...
