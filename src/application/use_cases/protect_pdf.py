"""Proteger un PDF con contraseña (AES-256) en un archivo nuevo, sin tocar el original."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import check_destination, controlled_errors
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.security import ProtectPdfOptions, ProtectPdfResult


@dataclass(frozen=True)
class ProtectRequest:
    """``options`` ya trae la contraseña validada y confirmada (``ProtectPdfOptions.create``).
    Su ``repr`` no muestra la contraseña."""

    source: Path
    destination: Path
    options: ProtectPdfOptions
    overwrite: bool = False


class ProtectPdfUseCase:
    """Escribe en un temporal junto al destino y lo confirma al final (escritura atómica).

    Si el PDF de origen ya está cifrado, debe haberse abierto antes con su contraseña actual
    (la sesión la recuerda en memoria); si no, falla con ``PasswordProtectedError`` sin crear
    nada. Cancelar o fallar descarta el temporal y no deja ningún archivo.
    """

    def __init__(
        self,
        validator: ValidateInputFile,
        engine: PdfEnginePort,
        files: FileStorePort,
        config: AppConfig,
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._files = files
        self._config = config

    def execute(
        self, request: ProtectRequest, progress: ProgressCallback, token: CancellationToken
    ) -> ProtectPdfResult:
        info = self._validator.execute(request.source)
        check_destination(
            self._files,
            request.destination,
            [request.source],
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        with controlled_errors():
            size_bytes = self._files.stat_input(request.source).size_bytes
            with self._files.begin_write(request.destination, size_bytes) as pending:
                self._engine.protect(
                    request.source, pending.temp_path, request.options, progress, token
                )
                final = pending.commit(token)
        return ProtectPdfResult(
            output_path=final,
            pages_processed=info.page_count,
            permissions=request.options.permissions,
        )
