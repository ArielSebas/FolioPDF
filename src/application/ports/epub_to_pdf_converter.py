"""Puerto del conversor EPUB a PDF."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken
from application.progress import ProgressCallback
from domain.epub_to_pdf import EpubToPdfOptions


@dataclass(frozen=True)
class EpubToPdfOutput:
    """``page_count`` son las páginas generadas; ``toc_entries`` las entradas del índice que se
    copiaron al PDF (0 si el libro no tenía índice o no se pudo usar)."""

    page_count: int
    toc_entries: int = 0


class EpubToPdfConverterPort(Protocol):
    def convert(
        self,
        source_epub: Path,
        output_pdf: Path,
        options: EpubToPdfOptions,
        token: CancellationToken,
        on_progress: ProgressCallback,
    ) -> EpubToPdfOutput:
        """Escribe en ``output_pdf`` el PDF de ``source_epub`` sin acceder a la red.
        Rechaza con ``InvalidEpubError`` un EPUB dañado o inseguro y con ``EpubDrmProtectedError``
        uno con protección anticopia.
        """
        ...