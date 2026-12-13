"""Puerto del conversor Markdown a PDF."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken
from application.progress import ProgressCallback
from domain.markdown_to_pdf import MarkdownToPdfOptions


@dataclass(frozen=True)
class MarkdownToPdfOutput:
    """``page_count`` son las páginas generadas; ``skipped_images`` las imágenes que se
    sustituyeron por su texto alternativo (remotas, fuera de la carpeta o no válidas)."""

    page_count: int
    skipped_images: int = 0


class MarkdownToPdfConverter(Protocol):
    def convert(
        self,
        source_md: Path,
        output_pdf: Path,
        options: MarkdownToPdfOptions,
        token: CancellationToken,
        on_progress: ProgressCallback,
    ) -> MarkdownToPdfOutput:
        """Escribe en ``output_pdf`` el PDF de ``source_md`` sin acceder a la red.
        Las imágenes solo se incrustan si son locales y están dentro de la carpeta del ``.md``.
        """
        ...