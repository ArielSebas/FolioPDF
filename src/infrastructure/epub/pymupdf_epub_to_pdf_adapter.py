"""Adaptador de EPUB a PDF sobre PyMuPDF (MuPDF lee EPUB sin dependencias extra).

Antes de entregar nada a MuPDF, el ``.epub`` se revisa como ZIP con la biblioteca estándar:

- número de entradas, suma descomprimida y nombres (sin ``..``, rutas absolutas ni unidades);
- cada entrada se descomprime una vez para comprobar su tamaño real y su CRC (frena las bombas
  ZIP con cabeceras falsas);
- estructura mínima (``META-INF/container.xml`` y ``mimetype`` correcto si existe);
- DRM en ``META-INF/encryption.xml`` (la ofuscación de fuentes sí se acepta).

El libro se abre desde memoria: MuPDF solo resuelve recursos dentro del propio ZIP, de modo que no
lee archivos del equipo ni accede a la red. Comprobado con PyMuPDF 2.1 / MuPDF 1.28:

- ``convert_to_pdf`` deja los enlaces internos apuntando a la página 1; se corrigen con los
  destinos que MuPDF resuelve en el EPUB;
- un enlace ``file:`` se convierte en una acción que abre un archivo local; tras convertir solo se
  conservan los enlaces internos y los web o de correo.

Los registros no incluyen rutas ni nombres de archivo.
"""
from __future__ import annotations

import io
import logging
import zipfile
import zlib
from pathlib import Path
from typing import Any, Final

import pymupdf

from application.cancellation import CancellationToken
from application.ports.epub_to_pdf_converter import EpubToPdfOutput
from application.progress import ProgressCallback
from domain.config import AppConfig
from domain.epub_to_pdf import (
    LIMIT_KIND_EPUB_CONTENT,
    MAX_EPUB_ENTRIES,
    MAX_EPUB_UNCOMPRESSED_BYTES,
    EpubToPdfOptions,
    check_epub_size,
    clean_metadata_text,
    has_epub_drm,
    is_allowed_link_uri,
    is_safe_epub_entry_name,
    normalize_toc,
)
from domain.errors import (
    EpubDrmProtectedError,
    FolioError,
    InvalidEpubError,
    LimitExceededError,
    UnexpectedError,
)
from domain.file_policy import LIMIT_KIND_PAGES
from domain.progress import ProgressUpdate
from infrastructure.pdf.gil_yield import GilYield

LOGGER = logging.getLogger("foliopdf.epub_to_pdf")

STAGE_CHECK: Final = "Revisando el libro EPUB"
STAGE_LAYOUT: Final = "Preparando las páginas"
STAGE_CONVERT: Final = "Convirtiendo a PDF"
STAGE_LINKS: Final = "Revisando enlaces e índice"
STAGE_SAVE: Final = "Guardando el PDF"

_TOTAL_UNITS: Final = 100
_CHECK_DONE: Final = 15
_LAYOUT_DONE: Final = 35
_CONVERT_DONE: Final = 70
_LINKS_DONE: Final = 95

_CONTAINER: Final = "meta-inf/container.xml"
_ENCRYPTION: Final = "meta-inf/encryption.xml"
_MIMETYPE: Final = "mimetype"
_EPUB_MIMETYPE: Final = b"application/epub+zip"
_MAX_MIMETYPE_BYTES: Final = 256
_READ_CHUNK: Final = 1024 * 1024
_ZIP_ENCRYPTED_FLAG: Final = 0x1
_LINK_MATCH_TOLERANCE: Final = 1.0  # puntos: el mismo enlace en el EPUB y en el PDF


class PyMuPdfEpubToPdfAdapter:
    """Implementa ``EpubToPdfConverterPort``."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config

    def convert(
        self,
        source_epub: Path,
        output_pdf: Path,
        options: EpubToPdfOptions,
        token: CancellationToken,
        on_progress: ProgressCallback,
    ) -> EpubToPdfOutput:
        token.raise_if_cancelled()
        name = source_epub.name
        gil = GilYield()
        try:
            on_progress(ProgressUpdate.of(0, _TOTAL_UNITS, STAGE_CHECK))
            check_epub_size(name, source_epub.stat().st_size)
            data = source_epub.read_bytes()
            check_epub_size(name, len(data))
            _check_archive(data, name, token, gil)
            on_progress(ProgressUpdate.of(_CHECK_DONE, _TOTAL_UNITS, STAGE_LAYOUT))
            document = _open_epub(data, name, options)
            try:
                return self._convert(document, name, output_pdf, token, on_progress, gil)
            finally:
                document.close()
        except FolioError:
            raise
        except Exception as error:
            # La traza queda solo en el registro local; al usuario le llega un error controlado.
            LOGGER.exception("Falló la conversión de EPUB a PDF (%s)", type(error).__name__)
            raise UnexpectedError from error

    def _convert(
        self,
        document: pymupdf.Document,
        name: str,
        output_pdf: Path,
        token: CancellationToken,
        on_progress: ProgressCallback,
        gil: GilYield,
    ) -> EpubToPdfOutput:
        pages = document.page_count
        if pages < 1:
            raise InvalidEpubError(name)
        if pages > self._config.max_pages:
            raise LimitExceededError(name, LIMIT_KIND_PAGES, self._config.max_pages)
        raw_toc: Any = document.get_toc(simple=True)
        metadata: Any = document.metadata or {}
        token.raise_if_cancelled()
        on_progress(ProgressUpdate.of(_LAYOUT_DONE, _TOTAL_UNITS, STAGE_CONVERT))
        pdf = pymupdf.open("pdf", document.convert_to_pdf())
        try:
            token.raise_if_cancelled()
            if pdf.page_count != pages:
                raise UnexpectedError
            on_progress(ProgressUpdate.of(_CONVERT_DONE, _TOTAL_UNITS, STAGE_LINKS, 0, pages))
            for index in range(pages):
                token.raise_if_cancelled()
                gil.tick()
                _repair_links(document[index], pdf[index])
                done = _CONVERT_DONE + (_LINKS_DONE - _CONVERT_DONE) * (index + 1) // pages
                on_progress(
                    ProgressUpdate.of(done, _TOTAL_UNITS, STAGE_LINKS, index + 1, pages)
                )
            toc_entries = _apply_toc(pdf, raw_toc)
            pdf.set_metadata(
                {
                    "title": clean_metadata_text(metadata.get("title")),
                    "author": clean_metadata_text(metadata.get("author")),
                }
            )
            token.raise_if_cancelled()
            on_progress(ProgressUpdate.of(_LINKS_DONE, _TOTAL_UNITS, STAGE_SAVE))
            # En memoria y luego al temporal: cerrar un guardado a medias dejaría el archivo
            # bloqueado en Windows.
            output_pdf.write_bytes(pdf.tobytes(garbage=3, deflate=True))
            on_progress(ProgressUpdate.of(_TOTAL_UNITS - 1, _TOTAL_UNITS, STAGE_SAVE))
        finally:
            pdf.close()
        return EpubToPdfOutput(page_count=pages, toc_entries=toc_entries)


# --- Revisión del ZIP -----------------------------------------------------------------------


def _check_archive(data: bytes, name: str, token: CancellationToken, gil: GilYield) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError, EOFError):
        raise InvalidEpubError(name) from None
    with archive:
        infos = archive.infolist()
        if not infos:
            raise InvalidEpubError(name)
        if len(infos) > MAX_EPUB_ENTRIES:
            raise LimitExceededError(name, LIMIT_KIND_EPUB_CONTENT, MAX_EPUB_ENTRIES)
        if sum(info.file_size for info in infos) > MAX_EPUB_UNCOMPRESSED_BYTES:
            raise LimitExceededError(name, LIMIT_KIND_EPUB_CONTENT, MAX_EPUB_UNCOMPRESSED_BYTES)
        for info in infos:
            if not is_safe_epub_entry_name(info.filename):
                raise InvalidEpubError(name)
            if info.flag_bits & _ZIP_ENCRYPTED_FLAG:
                raise EpubDrmProtectedError(name)  # contenido cifrado con contraseña de ZIP
        try:
            _verify_entries(archive, infos, name, token, gil)
            files = {info.filename.lower(): info for info in infos if not info.is_dir()}
            if _CONTAINER not in files:
                raise InvalidEpubError(name)
            mimetype = files.get(_MIMETYPE)
            if mimetype is not None and (
                mimetype.file_size > _MAX_MIMETYPE_BYTES
                or archive.read(mimetype).strip() != _EPUB_MIMETYPE
            ):
                raise InvalidEpubError(name)
            encryption = files.get(_ENCRYPTION)
            if encryption is not None and has_epub_drm(archive.read(encryption)):
                raise EpubDrmProtectedError(name)
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError):
            raise InvalidEpubError(name) from None


def _verify_entries(
    archive: zipfile.ZipFile,
    infos: list[zipfile.ZipInfo],
    name: str,
    token: CancellationToken,
    gil: GilYield,
) -> None:
    """Descomprime cada entrada (sin guardarla) para medir su tamaño real y validar el CRC."""
    total = 0
    for info in infos:
        token.raise_if_cancelled()
        if info.is_dir():
            continue
        with archive.open(info) as entry:
            while chunk := entry.read(_READ_CHUNK):
                total += len(chunk)
                if total > MAX_EPUB_UNCOMPRESSED_BYTES:
                    raise LimitExceededError(
                        name, LIMIT_KIND_EPUB_CONTENT, MAX_EPUB_UNCOMPRESSED_BYTES
                    )
                gil.tick()


def _open_epub(data: bytes, name: str, options: EpubToPdfOptions) -> pymupdf.Document:
    try:
        document = pymupdf.open(stream=data, filetype="epub")
    except Exception as error:
        LOGGER.info("MuPDF no pudo abrir un EPUB (%s)", type(error).__name__)
        raise InvalidEpubError(name) from None
    try:
        size = options.page_size
        document.layout(
            rect=pymupdf.Rect(0, 0, size.width_pt, size.height_pt),
            fontsize=options.font_size.points,
        )
        _ = document.page_count  # fuerza la maquetación completa aquí
    except Exception as error:
        document.close()
        LOGGER.info("MuPDF no pudo maquetar un EPUB (%s)", type(error).__name__)
        raise InvalidEpubError(name) from None
    return document


# --- Enlaces, índice ------------------------------------------------------------------------


def _repair_links(source: pymupdf.Page, target: pymupdf.Page) -> None:
    """Conserva los enlaces internos (con su destino real) y los web o de correo; quita el resto."""
    source_links: list[Any] = [
        link for link in source.get_links() if link.get("kind") == pymupdf.LINK_GOTO
    ]
    pages = target.parent.page_count
    for link in target.get_links():
        kind = link.get("kind")
        if kind == pymupdf.LINK_URI and is_allowed_link_uri(link.get("uri")):
            continue
        original = _same_link(link, source_links) if kind == pymupdf.LINK_GOTO else None
        if original is not None and 0 <= int(original.get("page", -1)) < pages:
            link["page"] = int(original["page"])
            link["to"] = original.get("to", pymupdf.Point(0, 0))
            target.update_link(link)
        else:
            target.delete_link(link)


def _same_link(link: Any, candidates: list[Any]) -> Any | None:
    area = pymupdf.Rect(link["from"])
    for candidate in candidates:
        other = pymupdf.Rect(candidate["from"])
        if all(
            abs(a - b) <= _LINK_MATCH_TOLERANCE
            for a, b in zip((area.x0, area.y0, area.x1, area.y1), (other.x0, other.y0, other.x1, other.y1))
        ):
            return candidate
    return None


def _apply_toc(pdf: pymupdf.Document, raw_toc: Any) -> int:
    entries = normalize_toc(raw_toc if isinstance(raw_toc, list) else [], pdf.page_count)
    if not entries:
        return 0
    try:
        pdf.set_toc([list(entry) for entry in entries])
    except Exception as error:
        LOGGER.info("Se omitió el índice del EPUB (%s)", type(error).__name__)
        return 0
    return len(entries)
