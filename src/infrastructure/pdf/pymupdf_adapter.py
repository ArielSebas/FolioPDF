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

import secrets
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
    EncryptedInsertNotAllowedError,
    EncryptedMergeNotAllowedError,
    FolioError,
    InputUnreadableError,
    NotAPdfError,
    PasswordProtectedError,
    PdfNotProtectedError,
    UnexpectedError,
    WrongPasswordError,
)
from domain.file_policy import InputProblem
from domain.images import check_render_limit
from domain.ocr_geometry import BoundingBox, px_to_pt
from domain.page_numbers import PageNumberPlan
from domain.progress import ProgressUpdate
from domain.scan_policy import PageMetrics, count_non_blank
from domain.security import Password, PdfPermissions, ProtectPdfOptions
from domain.text_search import MAX_SEARCH_MATCHES, SearchMatch, SearchResult
from domain.toc import TocEntry, normalize_toc
from domain.watermark import WatermarkPlan
from infrastructure.pdf.pymupdf_compression import compress_document
from infrastructure.pdf.pymupdf_stamps import stamp_page_numbers, stamp_watermark
from infrastructure.pdf.gil_yield import GilYield
from infrastructure.pdf.session_passwords import (
    SessionPasswords,
    open_unlocked,
    try_unlock,
    uses_encryption,
)

STAGE_EXTRACT = "Extrayendo páginas"
STAGE_MERGE = "Uniendo archivos"
STAGE_INSERT = "Insertando páginas"
STAGE_ROTATE = "Girando páginas"
STAGE_OVERLAY = "Creando PDF buscable"
STAGE_PROTECT = "Protegiendo con contraseña"
STAGE_UNLOCK = "Quitando la contraseña"
OWNER_PASSWORD_BYTES = 16
"""La clave de propietario son 32 caracteres hexadecimales aleatorios (el motor admite 40)."""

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


@contextmanager
def _without_chain(name: str) -> Iterator[None]:
    """Como ``_translated``, pero ningún error lleva la excepción original encadenada: las
    operaciones con contraseñas no dejan rastro del motor en la traza ni en el registro."""
    try:
        yield
    except FolioError:
        raise
    except pymupdf.FileNotFoundError:
        raise InputUnreadableError(name, InputProblem.NOT_FOUND) from None
    except PermissionError:
        raise InputUnreadableError(name, InputProblem.NO_PERMISSION) from None
    except pymupdf.FileDataError:
        raise NotAPdfError(name) from None
    except Exception:
        raise UnexpectedError from None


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

    def __init__(
        self,
        max_render_pixels: int = DEFAULT_MAX_RENDER_PIXELS,
        passwords: SessionPasswords | None = None,
        gil_yield: GilYield | None = None,
    ) -> None:
        self._gil = gil_yield if gil_yield is not None else GilYield()
        self._max_render_pixels = max_render_pixels
        self._passwords = passwords if passwords is not None else SessionPasswords()

    # --- Apertura e inspección ---------------------------------------------------------

    def inspect(self, path: Path, password: Password | None = None) -> PdfInfo:
        """Describe el archivo sin lanzar por contenido dañado (devuelve estructura inválida).
        Un PDF cifrado se abre con ``password`` o con la contraseña de la sesión."""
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
                return self._info_of(document, path, password)
            finally:
                document.close()

    def _info_of(
        self, document: pymupdf.Document, path: Path, password: Password | None = None
    ) -> PdfInfo:
        # ``needs_pass`` no cambia al autenticar y ``is_encrypted`` sí: se mide antes.
        encrypted = bool(document.needs_pass or document.is_encrypted)
        any_encryption = uses_encryption(document)
        if not try_unlock(document, self._passwords, path, password):
            return PdfInfo(0, True, True, True, True)
        pages = document.page_count
        valid = pages > 0 and not document.is_repaired
        return PdfInfo(pages, encrypted, False, valid, any_encryption)

    def open(self, path: Path) -> PdfDocumentHandle:
        with _translated(path.name):
            document = pymupdf.open(str(path))
            try:
                info = self._info_of(document, path)
                if info.needs_password:
                    raise PasswordProtectedError(path.name)
                if not info.is_structurally_valid:
                    raise NotAPdfError(path.name)
            except BaseException:
                document.close()
                raise
            return _PyMuPdfHandle(document, info, path.name)

    def authenticate(self, path: Path, password: Password) -> bool:
        """Comprueba la contraseña y, si es correcta, la recuerda solo en memoria."""
        with _without_chain(path.name):
            document = pymupdf.open(str(path))
            try:
                if not document.needs_pass:
                    return True  # no hay nada que autenticar: no se guarda nada
                correct = bool(document.authenticate(password.reveal()))
            finally:
                document.close()
        if correct:
            self._passwords.remember(path, password)
        return correct

    def forget_password(self, path: Path | None = None) -> None:
        self._passwords.forget(path)

    # --- Métricas y render -------------------------------------------------------------

    def page_metrics(self, doc: PdfDocumentHandle, page_index: int) -> PageMetrics:
        handle = _handle_of(doc)
        with _translated(handle.name), handle.use() as document:
            page = _check_page(document, page_index)
            chars = count_non_blank(page.get_text("text"))
            images = len(page.get_images())
        # «Analizando páginas» llama a esto una vez por página: cede el GIL por tiempo para que
        # la interfaz (scroll del visor) no se congele en documentos de cientos de páginas.
        self._gil.tick()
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
        *,
        page_selections: Sequence[Sequence[int] | None] | None = None,
    ) -> None:
        total = len(sources)
        if total < 1:
            raise UnexpectedError
        if page_selections is not None and len(page_selections) != total:
            raise UnexpectedError
        output = pymupdf.open()
        try:
            for done, path in enumerate(sources, start=1):
                token.raise_if_cancelled()
                chosen = page_selections[done - 1] if page_selections is not None else None
                with _translated(path.name):
                    # Cada archivo se abre aquí, en el hilo del worker, y se cierra al terminar.
                    try:
                        part, encrypted = open_unlocked(path, self._passwords)
                    except PasswordProtectedError:
                        raise EncryptedMergeNotAllowedError(path.name) from None
                    try:
                        if encrypted or uses_encryption(part):  # Unir nunca desprotege un archivo
                            raise EncryptedMergeNotAllowedError(path.name)
                        if chosen is None:
                            output.insert_pdf(part)
                        else:
                            if len(chosen) < 1:
                                raise UnexpectedError
                            for index in chosen:
                                _check_page(part, index)
                                token.raise_if_cancelled()
                                output.insert_pdf(part, from_page=index, to_page=index)
                    finally:
                        part.close()
                progress(ProgressUpdate.of(done, total, STAGE_MERGE))
            with _translated(dest.name):
                _save(output, dest)
        finally:
            output.close()

    def insert_pages(
        self,
        doc: PdfDocumentHandle,
        insertions: Mapping[int, Sequence[tuple[Path, Sequence[int]]]],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Documento nuevo: recorre las páginas del base y, delante de cada una, mete las partes
        de ese hueco (el hueco ``page_count`` es el final). Los huecos se miden siempre sobre el
        PDF base original.

        Una parte cifrada (aunque la sesión recuerde su contraseña o solo tenga permisos) se
        rechaza. La copia se guarda sin contraseña y ningún original se modifica.
        """
        handle = _handle_of(doc)
        if not insertions or any(
            not parts or any(len(indices) < 1 for _path, indices in parts)
            for parts in insertions.values()
        ):
            raise UnexpectedError
        with _translated(handle.name), handle.use() as source:
            base_count = int(source.page_count)
            if any(not 0 <= slot <= base_count for slot in insertions):
                raise UnexpectedError
            total = base_count + sum(
                len(indices) for parts in insertions.values() for _path, indices in parts
            )
            output = pymupdf.open()
            try:
                done = 0
                for pos in range(base_count + 1):
                    for part_path, indices in insertions.get(pos, ()):
                        token.raise_if_cancelled()
                        with _translated(part_path.name):
                            try:
                                part, encrypted = open_unlocked(part_path, self._passwords)
                            except PasswordProtectedError:
                                raise EncryptedInsertNotAllowedError(part_path.name) from None
                            try:
                                if encrypted or uses_encryption(part):
                                    raise EncryptedInsertNotAllowedError(part_path.name)
                                for index in indices:
                                    _check_page(part, index)
                                    token.raise_if_cancelled()
                                    output.insert_pdf(part, from_page=index, to_page=index)
                                    done += 1
                                    progress(ProgressUpdate.of(done, total, STAGE_INSERT))
                            finally:
                                part.close()
                    if pos < base_count:
                        token.raise_if_cancelled()
                        output.insert_pdf(source, from_page=pos, to_page=pos)
                        done += 1
                        progress(ProgressUpdate.of(done, total, STAGE_INSERT))
                token.raise_if_cancelled()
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

    def add_page_numbers(
        self,
        doc: PdfDocumentHandle,
        plan: PageNumberPlan,
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Números como texto vectorial Helvetica (ver ``pymupdf_stamps``). La copia se guarda
        sin cifrado: un PDF abierto con la contraseña de la sesión no la conserva."""
        handle = _handle_of(doc)
        with _without_chain(handle.name), handle.use() as document:
            stamp_page_numbers(document, plan, progress, token)
            token.raise_if_cancelled()
            _save_unencrypted(document, dest)

    def add_watermark(
        self,
        doc: PdfDocumentHandle,
        plan: WatermarkPlan,
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Marca de agua como texto vectorial con opacidad real (ver ``pymupdf_stamps``)."""
        handle = _handle_of(doc)
        with _without_chain(handle.name), handle.use() as document:
            stamp_watermark(document, plan, progress, token)
            token.raise_if_cancelled()
            _save_unencrypted(document, dest)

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
            compress_document(
                source, dest, level, progress, token, custom_strength, self._passwords
            )

    # --- Seguridad ---------------------------------------------------------------------

    def protect(
        self,
        source: Path,
        dest: Path,
        options: ProtectPdfOptions,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Cifra con AES-256 (``user_pw`` = la contraseña elegida).

        ``owner_pw`` es aleatoria y se descarta: así los permisos (imprimir, copiar) se
        graban de verdad y, aun así, quien conoce la contraseña puede abrir el PDF y quitarla
        con ``unlock`` (que no consulta los permisos). Si el origen ya estaba cifrado se
        abre con la contraseña de la sesión. Al terminar se reabre ``dest`` para comprobar que
        exige la contraseña, que esta sirve y que conserva las páginas.
        """
        password = options.password
        with _without_chain(source.name):
            token.raise_if_cancelled()
            document, _encrypted = open_unlocked(source, self._passwords)
            try:
                pages = int(document.page_count)
                progress(ProgressUpdate.of(0, _SECURITY_STEPS, STAGE_PROTECT))
                token.raise_if_cancelled()
                document.save(
                    str(dest),
                    garbage=1,
                    deflate=True,
                    encryption=pymupdf.PDF_ENCRYPT_AES_256,
                    user_pw=password.reveal(),
                    owner_pw=secrets.token_hex(OWNER_PASSWORD_BYTES),
                    permissions=_permission_flags(options.permissions),
                )
            finally:
                document.close()
            progress(ProgressUpdate.of(1, _SECURITY_STEPS, STAGE_PROTECT))
            token.raise_if_cancelled()
            _verify_protected(dest, password, pages)
            progress(ProgressUpdate.of(_SECURITY_STEPS, _SECURITY_STEPS, STAGE_PROTECT))

    def unlock(
        self,
        source: Path,
        dest: Path,
        password: Password | None,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Guarda una copia sin cifrado (``PDF_ENCRYPT_NONE``) tras autenticar."""
        with _without_chain(source.name):
            token.raise_if_cancelled()
            document = pymupdf.open(str(source))
            try:
                if not (document.needs_pass or document.is_encrypted):
                    raise PdfNotProtectedError(source.name)
                if not try_unlock(document, self._passwords, source, password):
                    raise WrongPasswordError
                pages = int(document.page_count)
                progress(ProgressUpdate.of(0, _SECURITY_STEPS, STAGE_UNLOCK))
                token.raise_if_cancelled()
                document.save(
                    str(dest), garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_NONE
                )
            finally:
                document.close()
            progress(ProgressUpdate.of(1, _SECURITY_STEPS, STAGE_UNLOCK))
            token.raise_if_cancelled()
            _verify_unlocked(dest, pages)
            progress(ProgressUpdate.of(_SECURITY_STEPS, _SECURITY_STEPS, STAGE_UNLOCK))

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

_SECURITY_STEPS = 3
_ALWAYS_ALLOWED = (
    pymupdf.PDF_PERM_ACCESSIBILITY
    | pymupdf.PDF_PERM_FORM
    | pymupdf.PDF_PERM_ANNOTATE
    | pymupdf.PDF_PERM_ASSEMBLE
    | pymupdf.PDF_PERM_MODIFY
)


def _permission_flags(permissions: PdfPermissions) -> int:
    """Bits de permisos del PDF. Lo que no se pide restringir queda permitido."""
    flags = int(_ALWAYS_ALLOWED)
    if permissions.allow_print:
        flags |= int(pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ)
    if permissions.allow_copy:
        flags |= int(pymupdf.PDF_PERM_COPY)
    return flags


def _verify_protected(dest: Path, password: Password, pages: int) -> None:
    """``dest`` exige contraseña, esta sirve y las páginas son las mismas."""
    with pymupdf.open(str(dest)) as check:
        if not check.needs_pass or not check.authenticate(password.reveal()):
            raise UnexpectedError
        if int(check.page_count) != pages:
            raise UnexpectedError


def _verify_unlocked(dest: Path, pages: int) -> None:
    """``dest`` se abre sin contraseña y conserva las páginas."""
    with pymupdf.open(str(dest)) as check:
        if check.needs_pass or check.is_encrypted or int(check.page_count) != pages:
            raise UnexpectedError


def _save(document: pymupdf.Document, dest: Path) -> None:
    document.save(str(dest), garbage=1, deflate=True)


def _save_unencrypted(document: pymupdf.Document, dest: Path) -> None:
    """Guarda sin cifrado aunque el documento se abriera con una contraseña."""
    document.save(str(dest), garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_NONE)
