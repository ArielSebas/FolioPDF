"""Puerto del conversor PDF <-> imágenes."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken
from application.ports.pdf_engine import PdfDocumentHandle
from application.progress import ProgressCallback
from domain.images import ImageExportOptions


class ImageConverterPort(Protocol):
    def pdf_to_images(
        self,
        engine_doc: PdfDocumentHandle,
        indices: Sequence[int],
        options: ImageExportOptions,
        out_dir: Path,
        base_name: str,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> list[Path]: ...

    def validate_images(self, paths: Sequence[Path]) -> None:
        """Lanza ``ImageDecodeError`` con el nombre y el motivo de la primera imagen inválida."""
        ...

    def images_to_pdf(
        self,
        paths: Sequence[Path],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None: ...