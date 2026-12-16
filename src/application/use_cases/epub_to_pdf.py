"""Crear un PDF nuevo a partir de un libro EPUB, sin red y sin tocar el original."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.epub_to_pdf_converter import EpubToPdfConverterPort
from application.ports.file_store import FileStorePort
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult, check_destination, controlled_errors
from domain.config import AppConfig, is_network_path
from domain.epub_to_pdf import EpubToPdfOptions, check_epub_size
from domain.errors import InputUnreadableError, PathInvalidError
from domain.file_policy import InputProblem
from domain.paths import PathProblem, validate_windows_path
from domain.progress import ProgressUpdate

STAGE_DONE = "EPUB convertido a PDF"
_ESTIMATE_FACTOR = 3  # el PDF suele pesar más que el EPUB comprimido (fuentes y páginas)


@dataclass(frozen=True)
class EpubToPdfRequest:
    source: Path
    destination: Path
    options: EpubToPdfOptions = EpubToPdfOptions()
    overwrite: bool = False


@dataclass(frozen=True)
class EpubToPdfOutcome:
    """Resultado confirmado y entradas del índice copiadas, para informar en la interfaz."""

    result: OperationResult
    toc_entries: int


class EpubToPdf:
    def __init__(
        self, converter: EpubToPdfConverterPort, files: FileStorePort, config: AppConfig
    ) -> None:
        self._converter = converter
        self._files = files
        self._config = config

    def execute(
        self,
        request: EpubToPdfRequest,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> EpubToPdfOutcome:
        token.raise_if_cancelled()
        size = self._validate_source(request.source)
        if is_network_path(str(request.destination)):
            raise PathInvalidError(PathProblem.NETWORK_PATH)
        check_destination(
            self._files,
            request.destination,
            [request.source],
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        token.raise_if_cancelled()
        with controlled_errors():
            with self._files.begin_write(request.destination, size * _ESTIMATE_FACTOR) as pending:
                output = self._converter.convert(
                    request.source, pending.temp_path, request.options, token, progress
                )
                final = pending.commit(token)
        progress(ProgressUpdate.of(1, 1, STAGE_DONE))
        return EpubToPdfOutcome(
            OperationResult((final,), (output.page_count,)), output.toc_entries
        )

    def _validate_source(self, source: Path) -> int:
        """Ruta local válida, archivo legible y tamaño aceptable; devuelve su peso en bytes."""
        if is_network_path(str(source)):
            raise PathInvalidError(PathProblem.NETWORK_PATH)
        validate_windows_path(str(source), self._config.max_path_length)
        stat = self._files.stat_input(source)
        if not stat.exists:
            raise InputUnreadableError(source.name, InputProblem.NOT_FOUND)
        if not stat.is_regular_file:
            raise InputUnreadableError(source.name, InputProblem.NOT_A_FILE)
        if not stat.is_readable:
            raise InputUnreadableError(source.name, InputProblem.NO_PERMISSION)
        check_epub_size(source.name, stat.size_bytes)
        return stat.size_bytes