"""Puerto del motor PDF."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken
from application.ports.ocr_engine import OcrPageResult
from application.progress import ProgressCallback
from domain.compression import CompressionLevel
from domain.scan_policy import PageMetrics
from domain.text_search import MAX_SEARCH_MATCHES, SearchResult
from domain.toc import TocEntry


class TextLayerStyle(Enum):
    """Cómo se escribe el texto reconocido por OCR en las páginas que reciben capa.

    ``INVISIBLE`` conserva la imagen escaneada y añade texto invisible (PDF buscable).
    ``VISIBLE_REPLACING_IMAGE`` quita las imágenes de esas páginas y escribe el texto visible,
    para motores que ignoran el texto invisible (conversión a Word).
    """

    INVISIBLE = "INVISIBLE"
    VISIBLE_REPLACING_IMAGE = "VISIBLE_REPLACING_IMAGE"


@dataclass(frozen=True)
class PdfInfo:
    page_count: int
    is_encrypted: bool
    needs_password: bool
    is_structurally_valid: bool


@dataclass(frozen=True)
class RenderedPage:
    page_index: int
    zoom_key: int
    width_px: int
    height_px: int
    pixels: bytes


class PdfDocumentHandle(Protocol):
    @property
    def info(self) -> PdfInfo: ...

    def close(self) -> None: ...

    def __enter__(self) -> PdfDocumentHandle: ...

    def __exit__(self, *exc: object) -> None: ...


class PdfEnginePort(Protocol):
    def inspect(self, path: Path) -> PdfInfo: ...

    def open(self, path: Path) -> PdfDocumentHandle: ...

    def page_metrics(self, doc: PdfDocumentHandle, page_index: int) -> PageMetrics: ...

    def page_size_pt(self, doc: PdfDocumentHandle, page_index: int) -> tuple[float, float]: ...

    def page_rotation(self, doc: PdfDocumentHandle, page_index: int) -> int: ...

    def render_page(self, doc: PdfDocumentHandle, page_index: int, zoom_key: int) -> RenderedPage: ...

    def render_page_png(self, doc: PdfDocumentHandle, page_index: int, dpi: int) -> bytes: ...

    def extract_pages(
        self,
        doc: PdfDocumentHandle,
        indices: Sequence[int],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None: ...

    def merge(
        self,
        sources: Sequence[Path],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None: ...

    def set_rotations(
        self,
        doc: PdfDocumentHandle,
        rotations: Mapping[int, int],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None: ...

    def overlay_text_layer(
        self,
        doc: PdfDocumentHandle,
        layers: Mapping[int, OcrPageResult],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
        style: TextLayerStyle = TextLayerStyle.INVISIBLE,
    ) -> None: ...

    def compress(
        self,
        source: Path,
        dest: Path,
        level: CompressionLevel,
        progress: ProgressCallback,
        token: CancellationToken,
        custom_strength: int | None = None,
    ) -> None:
        """Escribe en ``dest`` una versión optimizada de ``source`` sin rasterizar páginas.

        Conserva texto, enlaces e índice. Si el resultado no pesara menos que el original,
        deja en ``dest`` una copia fiel del original: nunca entrega un archivo más pesado.
        Comprueba ``token`` entre pasos y nunca modifica ``source``. Con ``custom_strength``
        (1 a 100) se aplica la compresión personalizada y ``level`` se ignora.
        """
        ...

    def search_text(
        self,
        doc: PdfDocumentHandle,
        query: str,
        token: CancellationToken,
        max_matches: int = MAX_SEARCH_MATCHES,
    ) -> SearchResult:
        """Busca `query` sin distinguir mayúsculas de minúsculas, página por página.

        Comprueba `token` en cada página y se detiene al reunir `max_matches`
        (`truncated=True`). Los rectángulos van en puntos y en coordenadas de la página
        tal como se muestra, con su rotación ya aplicada.
        """
        ...

    def read_toc(self, doc: PdfDocumentHandle) -> tuple[TocEntry, ...]:
        """Índice / marcadores del documento, sin entradas sin página válida."""
        ...
