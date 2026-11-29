"""Adaptador del motor PDF sobre PyMuPDF.

Regla de concurrencia: cada ``open`` crea su propio ``pymupdf.Document`` y nunca se comparte
entre workers. Como defensa adicional, cada manejador serializa todo uso de su documento con
un cerrojo, de modo que ni siquiera un uso indebido provoca acceso concurrente al motor.

Seguridad: PyMuPDF no ejecuta JavaScript ni acciones del PDF y este adaptador nunca sigue
enlaces ni abre archivos incrustados; el contenido activo se trata solo como datos.

Los métodos que escriben (``extract_pages``, ``merge``, ``set_rotations``,
``overlay_text_layer``) escriben siempre en la ruta temporal ``dest`` recibida. Los dos
últimos modifican en memoria el documento del manejador (nunca el archivo original: PyMuPDF
rechaza guardar sobre el original).
"""
from __future__ import annotations

import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path

import pymupdf

from application.cancellation import CancellationToken
from application.ports.ocr_engine import OcrPageResult
from application.ports.pdf_engine import PdfDocumentHandle, PdfInfo, RenderedPage, TextLayerStyle
from application.progress import ProgressCallback
from domain.compression import CompressionLevel
from domain.config import DEFAULT_MAX_RENDER_PIXELS
from domain.errors import (
    FolioError,
    InputUnreadableError,
    NotAPdfError,
    PasswordProtectedError,
    UnexpectedError,
)
from domain.file_policy import InputProblem
from domain.images import check_render_limit
from domain.ocr_geometry import BoundingBox, px_to_pt
from domain.progress import ProgressUpdate
from domain.scan_policy import PageMetrics, count_non_blank
from domain.text_search import MAX_SEARCH_MATCHES, SearchMatch, SearchResult
from domain.toc import TocEntry, normalize_toc
from infrastructure.pdf.pymupdf_compression import compress_document

STAGE_EXTRACT = "Extrayendo páginas"
STAGE_MERGE = "Uniendo archivos"
STAGE_ROTATE = "Girando páginas"
STAGE_OVERLAY = "Creando PDF buscable"

OCR_MARK_KEY = "FolioPDFOcr"
"""Clave propia en el diccionario de la página que marca la capa de texto de FolioPDF."""

ZOOM_UNITS_PER_ONE = 10_000  # zoom_key en centésimas de porcentaje: 10000 = 100 %
POINTS_PER_INCH = 72

pymupdf.TOOLS.mupdf_display_errors(False)


@contextmanager
def _translated(name: str) -> Iterator[None]:
    """Deja pasar los errores de dominio y traduce los del motor; nunca salen tipos de PyMuPDF."""
    try:
        yield
    except FolioError:
        raise
    except pymupdf.FileNotFoundError as error:
        raise InputUnreadableError(name, InputProblem.NOT_FOUND) from error
    except PermissionError as error:
        raise InputUnreadableError(name, InputProblem.NO_PERMISSION) from error
    except pymupdf.FileDataError as error:
        raise NotAPdfError(name) from error
    except (RuntimeError, ValueError, IndexError, TypeError, OSError) as error:
        raise UnexpectedError from error


class _PyMuPdfHandle:
    """Documento abierto. Un manejador pertenece a un solo worker."""

    def __init__(self, document: pymupdf.Document, info: PdfInfo, name: str) -> None:
        self._document: pymupdf.Document | None = document
        self._info = info
        self.name = name
        self._lock = threading.RLock()

    @property
    def info(self) -> PdfInfo:
        return self._info

    @contextmanager
    def use(self) -> Iterator[pymupdf.Document]:
        """Acceso exclusivo al documento; falla si el manejador ya está cerrado."""
        with self._lock:
            if self._document is None:
                raise UnexpectedError
            yield self._document

    def close(self) -> None:
        with self._lock:
            document, self._document = self._document, None
            if document is not None:
                document.close()

    def __enter__(self) -> PdfDocumentHandle:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _handle_of(doc: PdfDocumentHandle) -> _PyMuPdfHandle:
    if not isinstance(doc, _PyMuPdfHandle):
        raise UnexpectedError
    return doc


def _check_page(document: pymupdf.Document, page_index: int) -> pymupdf.Page:
    if not 0 <= page_index < document.page_count:
        raise UnexpectedError
    return document[page_index]


class PyMuPdfAdapter:
    """Implementa ``PdfEnginePort``.

    ``render_page`` y ``render_page_png`` rechazan, antes de reservar memoria, una página cuya
    imagen superaría ``max_render_pixels`` (``PageTooLargeError``).
    """

    def __init__(self, max_render_pixels: int = DEFAULT_MAX_RENDER_PIXELS) -> None:
        self._max_render_pixels = max_render_pixels

    # --- Apertura e inspección ---------------------------------------------------------

    def inspect(self, path: Path) -> PdfInfo:
        """Describe el archivo sin lanzar por contenido dañado (devuelve estructura inválida)."""
        try:
            document = pymupdf.open(str(path))
        except pymupdf.FileNotFoundError as error:
            raise InputUnreadableError(path.name, InputProblem.NOT_FOUND) from error
        except PermissionError as error:
            raise InputUnreadableError(path.name, InputProblem.NO_PERMISSION) from error
        except (pymupdf.FileDataError, RuntimeError, ValueError):
            return PdfInfo(0, False, False, False)
        with _translated(path.name):
            try:
                return self._info_of(document)
            finally:
                document.close()

    @staticmethod
    def _info_of(document: pymupdf.Document) -> PdfInfo:
        if document.needs_pass:
            return PdfInfo(0, True, True, True)
        pages = document.page_count
        valid = pages > 0 and not document.is_repaired
        return PdfInfo(pages, bool(document.is_encrypted), False, valid)

    def open(self, path: Path) -> PdfDocumentHandle:
        with _translated(path.name):
            document = pymupdf.open(str(path))
            try:
                info = self._info_of(document)
                if info.needs_password:
                    raise PasswordProtectedError(path.name)
                if not info.is_structurally_valid:
                    raise NotAPdfError(path.name)
            except BaseException:
                document.close()
                raise
            return _PyMuPdfHandle(document, info, path.name)

    # --- Métricas y render -------------------------------------------------------------

    def page_metrics(self, doc: PdfDocumentHandle, page_index: int) -> PageMetrics:
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            page = _check_page(document, page_index)
            chars = count_non_blank(page.get_text("text"))
            images = len(page.get_images())
        return PageMetrics(non_blank_chars=chars, raster_images=images)

    def page_size_pt(self, doc: PdfDocumentHandle, page_index: int) -> tuple[float, float]:
        """Ancho y alto en puntos tal como se muestra la página (con su rotación aplicada)."""
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            rect = _check_page(document, page_index).rect
            return float(rect.width), float(rect.height)

    def page_rotation(self, doc: PdfDocumentHandle, page_index: int) -> int:
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            return int(_check_page(document, page_index).rotation)

    def render_page(self, doc: PdfDocumentHandle, page_index: int, zoom_key: int) -> RenderedPage:
        """Píxeles RGB (3 bytes por píxel, filas contiguas) a ``zoom_key / 10000`` de escala."""
        if zoom_key <= 0:
            raise UnexpectedError
        scale = zoom_key / ZOOM_UNITS_PER_ONE
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            page = _check_page(document, page_index)
            self._check_size(page, scale, page_index)
            pixmap = page.get_pixmap(
                matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False
            )
            return RenderedPage(
                page_index=page_index,
                zoom_key=zoom_key,
                width_px=int(pixmap.width),
                height_px=int(pixmap.height),
                pixels=bytes(pixmap.samples),
            )

    def render_page_png(self, doc: PdfDocumentHandle, page_index: int, dpi: int) -> bytes:
        if dpi <= 0:
            raise UnexpectedError
        scale = dpi / POINTS_PER_INCH
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            page = _check_page(document, page_index)
            self._check_size(page, scale, page_index)
            pixmap = page.get_pixmap(
                matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False
            )
            return bytes(pixmap.tobytes("png"))

    def _check_size(self, page: pymupdf.Page, scale: float, page_index: int) -> None:
        rect = page.rect
        check_render_limit(
            float(rect.width), float(rect.height), scale, self._max_render_pixels, page_index + 1
        )

    # --- Escritura ---------------------------------------------------------------------

    def extract_pages(
        self,
        doc: PdfDocumentHandle,
        indices: Sequence[int],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        handle = _handle_of(doc)
        total = len(indices)
        if total < 1:
            raise UnexpectedError
        with _translated(handle.name), handle.use() as source:
            output = pymupdf.open()
            try:
                for done, index in enumerate(indices, start=1):
                    token.raise_if_cancelled()
                    _check_page(source, index)
                    output.insert_pdf(source, from_page=index, to_page=index)
                    progress(ProgressUpdate.of(done, total, STAGE_EXTRACT))
                _save(output, dest)
            finally:
                output.close()

    def merge(
        self,
        sources: Sequence[Path],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        total = len(sources)
        if total < 1:
            raise UnexpectedError
        output = pymupdf.open()
        try:
            for done, path in enumerate(sources, start=1):
                token.raise_if_cancelled()
                with _translated(path.name):
                    # Cada archivo se abre aquí, en el hilo del worker, y se cierra al terminar.
                    with pymupdf.open(str(path)) as part:
                        if part.needs_pass:
                            raise PasswordProtectedError(path.name)
                        output.insert_pdf(part)
                progress(ProgressUpdate.of(done, total, STAGE_MERGE))
            with _translated(dest.name):
                _save(output, dest)
        finally:
            output.close()

    def set_rotations(
        self,
        doc: PdfDocumentHandle,
        rotations: Mapping[int, int],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """``rotations`` asigna la rotación final (0/90/180/270) de las páginas indicadas."""
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            total = document.page_count
            if total < 1:
                raise UnexpectedError
            for index in range(total):
                token.raise_if_cancelled()
                if index in rotations:
                    document[index].set_rotation(rotations[index])
                progress(ProgressUpdate.of(index + 1, total, STAGE_ROTATE))
            _save(document, dest)

    def overlay_text_layer(
        self,
        doc: PdfDocumentHandle,
        layers: Mapping[int, OcrPageResult],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
        style: TextLayerStyle = TextLayerStyle.INVISIBLE,
    ) -> None:
        """Añade el texto reconocido sobre las páginas de ``layers``.

        Con ``INVISIBLE`` (por defecto) el texto es invisible (``render_mode=3``) y la imagen
        se conserva. Con ``VISIBLE_REPLACING_IMAGE`` se quitan las imágenes de esas páginas
        (sin dibujar cajas) y el texto se escribe visible en negro (``render_mode=0``).

        Las páginas que ya llevan la marca ``FolioPDFOcr`` se omiten, así que aplicar la capa
        dos veces no duplica el texto. Solo se admite texto Latin-1 (español e inglés); los
        demás caracteres se sustituyen por ``?``.
        """
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            pages = sorted(layers)
            total = max(len(pages), 1)
            for done, index in enumerate(pages, start=1):
                token.raise_if_cancelled()
                page = _check_page(document, index)
                if not _is_marked(document, page):
                    if style is TextLayerStyle.VISIBLE_REPLACING_IMAGE:
                        _remove_images(page)
                    _write_text(page, layers[index], style)
                    document.xref_set_key(page.xref, OCR_MARK_KEY, "true")
                progress(ProgressUpdate.of(done, total, STAGE_OVERLAY))
            _save(document, dest)

    def compress(
        self,
        source: Path,
        dest: Path,
        level: CompressionLevel,
        progress: ProgressCallback,
        token: CancellationToken,
        custom_strength: int | None = None,
    ) -> None:
        """Optimiza ``source`` en ``dest`` sin rasterizar páginas (ver ``pymupdf_compression``).

        Abre su propio documento: no usa ni modifica ningún manejador abierto.
        """
        with _translated(source.name):
            compress_document(source, dest, level, progress, token, custom_strength)

    # --- Búsqueda e índice -------------------------------------------------------------

    def search_text(
        self,
        doc: PdfDocumentHandle,
        query: str,
        token: CancellationToken,
        max_matches: int = MAX_SEARCH_MATCHES,
    ) -> SearchResult:
        """Busca ``query`` (sin distinguir mayúsculas) y devuelve los rectángulos por página.

        ``search_for`` da coordenadas sin rotar; se multiplican por ``rotation_matrix`` para
        que coincidan con la página tal como se muestra (la misma que ``page_size_pt``).
        """
        if not query or max_matches < 1:
            return SearchResult(query=query)
        handle = _handle_of(doc)
        matches: list[SearchMatch] = []
        truncated = False
        with _translated(handle.name), handle.use() as document:
            for index in range(document.page_count):
                token.raise_if_cancelled()
                page = document[index]
                rects = page.search_for(query)
                for rect in rects:
                    if len(matches) >= max_matches:
                        truncated = True
                        break
                    shown = pymupdf.Rect(rect) * page.rotation_matrix
                    matches.append(
                        SearchMatch(
                            page_index=index,
                            rect=BoundingBox(
                                left=float(shown.x0),
                                top=float(shown.y0),
                                right=float(shown.x1),
                                bottom=float(shown.y1),
                            ),
                        )
                    )
                if truncated:
                    break
        return SearchResult(query=query, matches=tuple(matches), truncated=truncated)

    def read_toc(self, doc: PdfDocumentHandle) -> tuple[TocEntry, ...]:
        """Marcadores del PDF; las entradas sin página válida se descartan."""
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            raw = document.get_toc(simple=True)
            page_count = int(document.page_count)
        return normalize_toc(((e[0], e[1], e[2]) for e in raw), page_count)


def _is_marked(document: pymupdf.Document, page: pymupdf.Page) -> bool:
    kind, value = document.xref_get_key(page.xref, OCR_MARK_KEY)
    return bool(kind != "null" and value == "true")


def _remove_images(page: pymupdf.Page) -> None:
    """Quita las imágenes de la página sin pintar nada en su lugar (``fill=False``)."""
    # ``fill=False`` no pinta nada; ``None`` pintaría blanco. El stub de PyMuPDF solo admite secuencias.
    page.add_redact_annot(page.rect, fill=False)  # type: ignore[arg-type]
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_NONE,
    )


def _write_text(page: pymupdf.Page, layer: OcrPageResult, style: TextLayerStyle) -> None:
    """Escribe la capa de texto. Visible: una línea por ``insert_text`` (con espacios normales,
    para que ``pdf2docx`` no una las palabras); invisible o sin líneas: palabra por palabra."""
    visible = style is TextLayerStyle.VISIBLE_REPLACING_IMAGE
    if visible and layer.lines:
        fragments: list[tuple[str, BoundingBox]] = [(line.text, line.box_px) for line in layer.lines]
    else:
        fragments = [(word.text, word.box_px) for word in layer.words]
    rotation = int(page.rotation)
    derotate = page.derotation_matrix
    for raw, box_px in fragments:
        text = raw.strip().encode("latin-1", errors="replace").decode("latin-1")
        if not text:
            continue
        box = px_to_pt(box_px, layer.dpi)  # coordenadas de la página tal como se ve
        height = max(box.bottom - box.top, 1.0)
        fontsize = max(height * 0.85, 1.0)
        origin = pymupdf.Point(box.left, box.bottom - height * 0.2) * derotate
        morph = None
        natural = pymupdf.get_text_length(text, fontname="helv", fontsize=fontsize)
        width = box.right - box.left
        if natural > 0 and width > 0:
            if rotation == 0:
                factor = min(max(width / natural, 0.1), 10.0)
                morph = (origin, pymupdf.Matrix(factor, 1))
            elif natural > width:
                # Con la página girada ``morph`` no estira a lo largo del texto: se reduce la
                # letra para que una línea larga no se salga de la página.
                fontsize = max(fontsize * width / natural, 1.0)
        page.insert_text(
            origin,
            text,
            fontname="helv",
            fontsize=fontsize,
            render_mode=0 if visible else 3,
            color=(0, 0, 0),
            rotate=rotation,  # el texto gira como la página para verse derecho
            morph=morph,
        )

def _save(document: pymupdf.Document, dest: Path) -> None:
    document.save(str(dest), garbage=1, deflate=True)
