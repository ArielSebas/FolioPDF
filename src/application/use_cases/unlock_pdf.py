"""Quitar la contraseña de un PDF en un archivo nuevo, sin tocar el original."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import check_destination, controlled_errors
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import PdfNotProtectedError
from domain.security import Password, UnlockPdfResult


class PdfProtection(StrEnum):
    """Qué hace falta para quitar la contraseña de un archivo."""

    NOT_PROTECTED = "NOT_PROTECTED"
    NEEDS_PASSWORD = "NEEDS_PASSWORD"
    OPEN_IN_SESSION = "OPEN_IN_SESSION"
    """Tiene contraseña, pero ya se abrió en esta sesión: no hay que pedirla otra vez."""


@dataclass(frozen=True)
class UnlockRequest:
    """``password`` es ``None`` cuando el PDF ya se abrió en la sesión. Su ``repr`` no la
    muestra."""

    source: Path
    destination: Path
    password: Password | None = None
    overwrite: bool = False


class UnlockPdfUseCase:
    """Una contraseña incorrecta o un PDF sin contraseña fallan antes de crear nada: no
    queda ni el archivo de salida ni temporales. Cancelar o fallar descarta el temporal."""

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

    def protection_of(self, source: Path) -> PdfProtection:
        """Qué hay que pedir antes de quitar la contraseña de ``source``."""
        info = self._validator.describe(source)
        if info.needs_password:
            return PdfProtection.NEEDS_PASSWORD
        if info.is_encrypted:
            return PdfProtection.OPEN_IN_SESSION
        return PdfProtection.NOT_PROTECTED

    def check_password(self, source: Path, password: Password) -> None:
        """Comprueba, sin escribir nada, que ``password`` abre ``source``.

        Lanza ``WrongPasswordError`` si no sirve (o el error tipado del archivo). No crea
        archivos ni temporales, no recuerda la contraseña y no la registra. Sirve para avisar
        antes de pedir dónde guardar; ``execute`` vuelve a validarla.
        """
        self._validator.execute(source, password)

    def execute(
        self, request: UnlockRequest, progress: ProgressCallback, token: CancellationToken
    ) -> UnlockPdfResult:
        info = self._validator.execute(request.source, request.password)
        if not info.is_encrypted:
            raise PdfNotProtectedError(request.source.name)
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
                self._engine.unlock(
                    request.source, pending.temp_path, request.password, progress, token
                )
                final = pending.commit(token)
        return UnlockPdfResult(output_path=final, pages_processed=info.page_count)

