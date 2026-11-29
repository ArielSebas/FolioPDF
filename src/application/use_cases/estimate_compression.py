"""Estimar el peso real que tendría un PDF comprimido, sin dejar nada en disco."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort
from application.use_cases.common import controlled_errors
from application.use_cases.validate_input import ValidateInputFile
from domain.compression import DEFAULT_COMPRESSION_LEVEL, CompressionEstimate, resolve_choice
from domain.progress import ProgressUpdate

_SUFFIX = ".pdf"


def _ignore_progress(update: ProgressUpdate) -> None:
    return None


@dataclass(frozen=True)
class EstimateRequest:
    """Misma elección que ``CompressRequest``: nivel o intensidad personalizada."""

    source: Path
    level: object = DEFAULT_COMPRESSION_LEVEL
    custom_strength: object | None = None


class EstimatePdfCompressionUseCase:
    """Comprime de verdad hacia un temporal efímero propio, mide su tamaño y lo borra siempre
    (éxito, cancelación o error). Solo devuelve tamaños: la interfaz nunca ve la ruta."""

    def __init__(
        self, validator: ValidateInputFile, engine: PdfEnginePort, files: FileStorePort
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._files = files

    def execute(self, request: EstimateRequest, token: CancellationToken) -> CompressionEstimate:
        level, strength = resolve_choice(request.level, request.custom_strength)
        self._validator.execute(request.source)
        token.raise_if_cancelled()
        with controlled_errors():
            original_bytes = self._files.stat_input(request.source).size_bytes
            with self._files.make_scratch_temp(_SUFFIX) as scratch:
                # Al salir del ``with`` (con o sin error) el temporal se borra de inmediato.
                self._engine.compress(
                    request.source, scratch.path, level, _ignore_progress, token, strength
                )
                estimated_bytes = self._files.stat_input(scratch.path).size_bytes
        return CompressionEstimate(original_bytes, estimated_bytes)
