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
from domain.page_numbers import PageNumberPlan
from domain.scan_policy import PageMetrics
from domain.security import Password, ProtectPdfOptions
from domain.text_search import MAX_SEARCH_MATCHES, SearchResult
from domain.toc import TocEntry
from domain.watermark import WatermarkPlan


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
    uses_encryption: bool = False
    """Cualquier cifrado, incluso solo de permisos (sin contraseña para abrir). Unir lo rechaza."""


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
    def inspect(self, path: Path, password: Password | None = None) -> PdfInfo:
        """Describe el archivo sin lanzar por contenido dañado.

        Si está cifrado, lo abre con ``password`` o, si no se da, con la contraseña que la
        sesión recuerda para esa ruta (ver ``authenticate``). Si sigue bloqueado devuelve
        ``needs_password=True``. ``is_encrypted`` indica que el archivo tenía contraseña
        aunque ya se haya autenticado. Nunca guarda ``password``.
        """
        ...

    def open(self, path: Path) -> PdfDocumentHandle: ...

    def authenticate(self, path: Path, password: Password) -> bool:
        """Comprueba ``password`` contra el PDF cifrado de ``path``. Si es correcta, la
        recuerda SOLO en memoria (nunca en disco ni en registros) para ``open``, ``inspect``,
        ``merge``, ``compress`` y la conversión a Word de esa ruta, y devuelve ``True``."""
        ...

    def forget_password(self, path: Path | None = None) -> None:
        """Olvida la contraseña recordada de ``path`` o, sin argumento, todas."""
        ...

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
        *,
        page_selections: Sequence[Sequence[int] | None] | None = None,
    ) -> None:
        """Une ``sources`` en ``dest``. Sin ``page_selections`` entra cada PDF completo.

        Con ``page_selections`` (misma longitud que ``sources``) cada ``None`` une ese PDF completo
        y cada secuencia de índices base 0 inserta solo esas páginas, en ese orden. Un PDF cifrado
        se rechaza siempre (``EncryptedMergeNotAllowedError``). Nunca modifica los originales.
        """
        ...

    def insert_pages(
        self,
        doc: PdfDocumentHandle,
        insertions: Mapping[int, Sequence[tuple[Path, Sequence[int]]]],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Escribe en ``dest`` el PDF de ``doc`` con las partes de ``insertions`` ya metidas.

        Cada clave ``slot`` (``0 <= slot <= doc.info.page_count``) es el índice base 0 de la página
        ORIGINAL delante de la cual entran sus partes (``page_count`` es el final), y cada parte es
        una ruta con sus páginas base 0, en el orden exacto de la secuencia. Las partes externas
        nunca pueden estar cifradas (``EncryptedInsertNotAllowedError``). La copia no lleva
        contraseña aunque ``doc`` se abriera con la de la sesión. Comprueba ``token`` y nunca
        modifica los originales.
        """
        ...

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

    def add_page_numbers(
        self,
        doc: PdfDocumentHandle,
        plan: PageNumberPlan,
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Escribe en ``dest`` una copia de ``doc`` con los números de ``plan`` como texto
        vectorial (fuente estándar, sin rasterizar). Cada número queda derecho en el borde
        visual elegido aunque la página esté girada. Conserva texto e índice y no lleva
        contraseña, aunque ``doc`` se abriera con la de la sesión. Comprueba ``token`` página
        a página y nunca modifica el archivo original.
        """
        ...

    def add_watermark(
        self,
        doc: PdfDocumentHandle,
        plan: WatermarkPlan,
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Escribe en ``dest`` una copia de ``doc`` con la marca de agua de ``plan`` como texto
        vectorial con transparencia real, centrada o repetida según el tamaño y la rotación de
        cada página. Mismas garantías que ``add_page_numbers``.
        """
        ...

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

    def protect(
        self,
        source: Path,
        dest: Path,
        options: ProtectPdfOptions,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Escribe en ``dest`` una copia de ``source`` cifrada con AES-256.

        La contraseña de ``options`` abre el documento. Los permisos de ``options`` se aplican
        con una clave de propietario aleatoria que no se guarda: quien abre con la contraseña
        puede volver a quitarla con ``unlock``. Conserva texto, índice y estructura. Si
        ``source`` ya estaba cifrado se usa la contraseña recordada por la sesión. Comprueba
        ``token`` entre pasos y nunca modifica ``source``.
        """
        ...

    def unlock(
        self,
        source: Path,
        dest: Path,
        password: Password | None,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Escribe en ``dest`` una copia de ``source`` sin cifrado.

        Autentica con ``password`` o, si es ``None``, con la contraseña recordada por la
        sesión. Lanza ``WrongPasswordError`` si no sirve y ``PdfNotProtectedError`` si el
        archivo no estaba cifrado. Nunca modifica ``source``.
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
