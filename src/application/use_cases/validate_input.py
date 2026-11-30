"""Validación de un archivo PDF de entrada y apertura para el visor."""
from __future__ import annotations

from pathlib import Path

from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort, PdfInfo
from application.use_cases.common import controlled_errors
from domain.config import AppConfig
from domain.errors import (
    InputUnreadableError,
    NotAPdfError,
    PasswordProtectedError,
    WrongPasswordError,
)
from domain.file_policy import SIGNATURE_LENGTH, InputProblem, check_limits, check_signature
from domain.paths import validate_windows_path
from domain.security import Password


class ValidateInputFile:
    """Ruta -> existencia, archivo regular, lectura -> tamaño 0 -> firma -> cifrado y
    estructura -> límites. Devuelve ``PdfInfo`` o lanza el error tipado."""

    def __init__(self, files: FileStorePort, engine: PdfEnginePort, config: AppConfig) -> None:
        self._files = files
        self._engine = engine
        self._config = config

    def execute(self, path: Path, password: Password | None = None) -> PdfInfo:
        """Con ``password`` abre un PDF cifrado; si no sirve lanza ``WrongPasswordError``.
        Sin ella, un PDF cifrado lanza ``PasswordProtectedError`` salvo que la sesión ya
        recuerde su contraseña (ver ``PdfEnginePort.authenticate``)."""
        info, size_bytes = self._inspect(path, password)
        name = path.name
        with controlled_errors():
            if info.needs_password:
                if password is not None:
                    raise WrongPasswordError
                raise PasswordProtectedError(name)
            check_limits(
                name,
                size_bytes,
                info.page_count,
                self._config.max_file_size_bytes,
                self._config.max_pages,
            )
            return info

    def describe(self, path: Path) -> PdfInfo:
        """Como ``execute`` sin exigir contraseña ni revisar límites: un PDF cifrado y aún
        bloqueado se devuelve con ``needs_password=True``. Sirve para decidir qué pedir."""
        return self._inspect(path, None)[0]

    def _inspect(self, path: Path, password: Password | None) -> tuple[PdfInfo, int]:
        validate_windows_path(str(path), self._config.max_path_length)
        name = path.name
        with controlled_errors():
            stat = self._files.stat_input(path)
            if not stat.exists:
                raise InputUnreadableError(name, InputProblem.NOT_FOUND)
            if not stat.is_regular_file:
                raise InputUnreadableError(name, InputProblem.NOT_A_FILE)
            if not stat.is_readable:
                raise InputUnreadableError(name, InputProblem.NO_PERMISSION)
            header = (
                self._files.read_header(path, SIGNATURE_LENGTH) if stat.size_bytes > 0 else b""
            )
            check_signature(name, stat.size_bytes, header)
            info = (
                self._engine.inspect(path)
                if password is None
                else self._engine.inspect(path, password)
            )
            if not info.is_structurally_valid:
                raise NotAPdfError(name)
            return info, stat.size_bytes


class OpenDocument:
    """Valida el archivo y lo abre. Quien llama debe cerrar el manejador devuelto."""

    def __init__(self, validator: ValidateInputFile, engine: PdfEnginePort) -> None:
        self._validator = validator
        self._engine = engine

    def execute(self, path: Path) -> PdfDocumentHandle:
        self._validator.execute(path)
        with controlled_errors():
            return self._engine.open(path)