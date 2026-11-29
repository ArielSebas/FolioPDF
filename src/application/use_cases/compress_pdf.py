"""Comprimir y optimizar un PDF en un archivo nuevo, sin tocar el original."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import check_destination, controlled_errors
from application.use_cases.validate_input import ValidateInputFile
from domain.compression import (
    DEFAULT_COMPRESSION_LEVEL,
    CompressionResult,
    parse_compression_level,
    parse_custom_strength,
)
from domain.config import AppConfig


@dataclass(frozen=True)
class CompressRequest:
    """``level`` se valida en el dominio (por eso es ``object``): acepta ``CompressionLevel``
    o su nombre."""

    source: Path
    destination: Path
    level: object = DEFAULT_COMPRESSION_LEVEL
    overwrite: bool = False
    custom_strength: object | None = None
    """Intensidad 1 a 100 de la opción personalizada; si se indica, ``level`` se ignora.
    Se valida en el dominio."""


class CompressPdfUseCase:
    """Escribe en un temporal junto al destino y lo confirma al final (escritura atómica).

    Si el motor no logra un archivo más liviano, el destino recibe una copia del original y el
    ``CompressionResult`` lo dice con honestidad (``was_reduced=False``).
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
        self, request: CompressRequest, progress: ProgressCallback, token: CancellationToken
    ) -> CompressionResult:
        strength = (
            None if request.custom_strength is None else parse_custom_strength(request.custom_strength)
        )
        level = parse_compression_level(request.level) if strength is None else DEFAULT_COMPRESSION_LEVEL
        info = self._validator.execute(request.source)
        check_destination(
            self._files,
            request.destination,
            [request.source],
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        with controlled_errors():
            original_bytes = self._files.stat_input(request.source).size_bytes
            with self._files.begin_write(request.destination, original_bytes) as pending:
                self._engine.compress(
                    request.source, pending.temp_path, level, progress, token, strength
                )
                final_bytes = self._files.stat_input(pending.temp_path).size_bytes
                final = pending.commit(token)
        return CompressionResult(
            output_path=final,
            original_bytes=original_bytes,
            final_bytes=final_bytes,
            pages_processed=info.page_count,
        )
