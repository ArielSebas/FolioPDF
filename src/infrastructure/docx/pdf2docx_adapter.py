"""Adaptador de conversión PDF a Word sobre ``pdf2docx``.

``pdf2docx`` no ofrece cancelación interna. Para poder comprobar el token entre lotes se usan
sus pasos públicos en lugar de una sola llamada a ``Converter.convert``: abrir y cargar las
páginas, analizar el documento, analizar las páginas por lotes (token y progreso entre lotes)
y, al final, generar un único ``.docx``. Llamar a ``convert`` por lote produciría varios
archivos sueltos.

El tamaño de lote por defecto es 1 página (fijado en la verificación de la tarea 16.2). El
análisis del documento y la escritura final del ``.docx`` son pasos únicos que no admiten
cancelación.
"""
from __future__ import annotations

import logging
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pymupdf

with warnings.catch_warnings():
    # pdf2docx importa el alias antiguo `fitz`, que avisa de su retirada; no afecta al uso.
    warnings.filterwarnings("ignore", category=FutureWarning, message=".*fitz.*")
    from pdf2docx import Converter

from application.cancellation import CancellationToken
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

LOGGER = logging.getLogger("foliopdf.docx")

DEFAULT_BATCH_SIZE = 1
STAGE_CONVERT = "Convirtiendo a Word"


class Pdf2DocxAdapter:
    """Implementa ``DocxConverterPort``."""

    def __init__(self, batch_size: int = DEFAULT_BATCH_SIZE) -> None:
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size debe ser un entero positivo")
        self._batch_size = batch_size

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
    ) -> None:
        """Convierte solo ``page_indices`` (base 0) y escribe un único ``.docx`` en ``dest``."""
        pages = list(dict.fromkeys(page_indices))
        if not pages:
            raise UnexpectedError
        if not source_pdf.is_file():
            raise InputUnreadableError(source_pdf.name, InputProblem.NOT_FOUND)
        _check_source(source_pdf)
        token.raise_if_cancelled()
        converter: Converter | None = None
        try:
            converter = Converter(str(source_pdf))
            self._convert(converter, source_pdf, dest, pages, progress, token)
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
    ) -> None:
        document = converter.fitz_doc
        if document.needs_pass:
            raise PasswordProtectedError(source_pdf.name)
        if min(pages) < 0 or max(pages) >= len(document):
            raise UnexpectedError
        settings = dict(converter.default_settings)
        settings.update(
            multi_processing=False, raw_exceptions=True, ignore_page_error=False, debug=False
        )
        converter.load_pages(pages=pages)
        token.raise_if_cancelled()
        converter.parse_document(**settings)
        total = len(pages)
        done = 0
        for start in range(0, total, self._batch_size):
            token.raise_if_cancelled()
            batch = pages[start : start + self._batch_size]
            for index in batch:
                converter.pages[index].parse(**settings)
            done += len(batch)
            progress(ProgressUpdate.of(done, total, STAGE_CONVERT))
        token.raise_if_cancelled()
        converter.make_docx(str(dest), **settings)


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