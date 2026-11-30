"""Adaptador de conversión PDF a Word sobre ``pdf2docx``.

``pdf2docx`` no ofrece cancelación interna. Para poder comprobar el token y informar el avance
se usan sus pasos públicos en lugar de una sola llamada a ``Converter.convert``:

1. abrir y cargar las páginas (``load_pages``);
2. analizar el documento (``parse_document``), un paso único que no admite cancelación;
3. analizar las páginas por lotes (``Page.parse``), con token y progreso entre lotes;
4. generar el Word página a página (``Page.make_docx`` sobre un ``Document`` de python-docx),
   con token y progreso entre páginas, y guardar el único ``.docx``.

El paso 4 reproduce ``Converter.make_docx`` de pdf2docx 0.5.13 (crear ``Document()``, llamar a
``make_docx`` de cada página ya analizada en el orden del documento y guardar). Ese método no
informa avance ni consulta ningún token, y con el texto de una captura pasada por OCR (cientos
de palabras sueltas) llegó a tardar más de un minuto por página.

Las páginas de ``ocr_pages`` se analizan con ``parse_stream_table=False``: la detección de tablas
sin bordes tomaba las palabras sueltas del OCR por una tabla enorme (una página de ~500 palabras
pasó de 69 s a 0,2 s). Las tablas con bordes se siguen detectando y las páginas nativas conservan
todos los ajustes por defecto.

Llamar a ``convert`` por lote produciría varios archivos sueltos.

El tamaño de lote por defecto es 1 página (fijado en la verificación de la tarea 16.2).
"""
from __future__ import annotations

import logging
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document

with warnings.catch_warnings():
    # pdf2docx importa el alias antiguo `fitz`, que avisa de su retirada; no afecta al uso.
    warnings.filterwarnings("ignore", category=FutureWarning, message=".*fitz.*")
    from pdf2docx import Converter

from application.cancellation import CancellationToken
from application.ports.docx_converter import docx_progress_units
from application.progress import ProgressCallback
from domain.errors import (
    FolioError,
    InputUnreadableError,
    NotAPdfError,
    PasswordProtectedError,
    UnexpectedError,
)
from domain.file_policy import InputProblem
from domain.progress import ProgressUpdate
from infrastructure.pdf.session_passwords import SessionPasswords

LOGGER = logging.getLogger("foliopdf.docx")

DEFAULT_BATCH_SIZE = 1
STAGE_ANALYZE = "Analizando el documento"
STAGE_CONVERT = "Convirtiendo a Word"
STAGE_BUILD = "Creando el documento Word"
STAGE_SAVE = "Guardando el archivo Word"

OCR_PAGE_OVERRIDES: Mapping[str, Any] = {"parse_stream_table": False}
"""Ajustes de pdf2docx que sustituyen a los normales en las páginas con texto de OCR."""


def page_settings(
    settings: Mapping[str, Any], page_index: int, ocr_pages: frozenset[int]
) -> dict[str, Any]:
    """Ajustes de ``Page.parse`` para ``page_index`` (índice del PDF, base 0)."""
    merged = dict(settings)
    if page_index in ocr_pages:
        merged.update(OCR_PAGE_OVERRIDES)
    return merged


class Pdf2DocxAdapter:
    """Implementa ``DocxConverterPort``."""

    def __init__(
        self, batch_size: int = DEFAULT_BATCH_SIZE, passwords: SessionPasswords | None = None
    ) -> None:
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size debe ser un entero positivo")
        self._batch_size = batch_size
        self._passwords = passwords if passwords is not None else SessionPasswords()

    @property
    def batch_size(self) -> int:
        return self._batch_size

    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        """Convierte solo ``page_indices`` (base 0) y escribe un único ``.docx`` en ``dest``.

        ``ocr_pages`` usa los mismos índices del PDF que ``page_indices`` (no posiciones dentro
        del rango). Informa ``docx_progress_units`` unidades en total.
        """
        pages = list(dict.fromkeys(page_indices))
        if not pages:
            raise UnexpectedError
        if not source_pdf.is_file():
            raise InputUnreadableError(source_pdf.name, InputProblem.NOT_FOUND)
        _check_source(source_pdf)
        token.raise_if_cancelled()
        converter: Converter | None = None
        try:
            # La contraseña de un PDF abierto en la sesión vive solo en memoria.
            remembered = self._passwords.lookup(source_pdf)
            converter = Converter(
                str(source_pdf), remembered.reveal() if remembered is not None else None
            )
            self._convert(converter, source_pdf, dest, pages, progress, token, ocr_pages)
        except FolioError:
            raise
        except Exception as error:
            # La traza queda solo en el registro local; al usuario le llega un error controlado.
            LOGGER.exception("Falló la conversión a Word (%s)", type(error).__name__)
            raise UnexpectedError from error
        finally:
            if converter is not None:
                converter.close()

    def _convert(
        self,
        converter: Any,
        source_pdf: Path,
        dest: Path,
        pages: list[int],
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int],
    ) -> None:
        document = converter.fitz_doc
        if document.needs_pass and not converter.password:
            raise PasswordProtectedError(source_pdf.name)
        if min(pages) < 0 or max(pages) >= len(document):
            raise UnexpectedError
        settings = dict(converter.default_settings)
        settings.update(
            multi_processing=False, raw_exceptions=True, ignore_page_error=False, debug=False
        )
        total = len(pages)
        units = docx_progress_units(total)

        def report(done: int, stage: str, step_done: int, step_total: int) -> None:
            progress(ProgressUpdate.of(done, units, stage, step_done, step_total))

        converter.load_pages(pages=pages)
        token.raise_if_cancelled()
        report(0, STAGE_ANALYZE, 0, 1)
        converter.parse_document(**settings)
        report(1, STAGE_ANALYZE, 1, 1)

        report(1, STAGE_CONVERT, 0, total)
        parsed = 0
        for start in range(0, total, self._batch_size):
            token.raise_if_cancelled()
            batch = pages[start : start + self._batch_size]
            for index in batch:
                converter.pages[index].parse(**page_settings(settings, index, ocr_pages))
            parsed += len(batch)
            report(1 + parsed, STAGE_CONVERT, parsed, total)

        # Igual que ``Converter.make_docx``: las páginas analizadas, en el orden del documento.
        built = [converter.pages[index] for index in sorted(pages) if converter.pages[index].finalized]
        if not built:
            raise UnexpectedError
        docx_file = Document()
        report(1 + total, STAGE_BUILD, 0, len(built))
        for number, page in enumerate(built, start=1):
            token.raise_if_cancelled()
            page.make_docx(docx_file)
            report(1 + total + number, STAGE_BUILD, number, len(built))

        token.raise_if_cancelled()
        report(1 + 2 * total, STAGE_SAVE, 0, 1)
        docx_file.save(str(dest))
        report(units, STAGE_SAVE, 1, 1)


def _check_source(source_pdf: Path) -> None:
    """Abre y cierra el PDF con PyMuPDF antes de entregarlo a ``pdf2docx``.

    Si el archivo está dañado, ``Converter`` falla en su constructor y su documento a medio
    abrir queda retenido por la traza de la excepción (en Windows el archivo sigue bloqueado).
    Se traduce sin encadenar la excepción del motor para no conservar esa traza.
    """
    try:
        document = pymupdf.open(str(source_pdf))
    except Exception:
        damaged = True
    else:
        damaged = False
        document.close()
    if damaged:
        raise NotAPdfError(source_pdf.name)
