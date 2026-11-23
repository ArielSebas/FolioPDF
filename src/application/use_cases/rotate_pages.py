"""Rotar páginas de un PDF y guardar el resultado en un PDF nuevo."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import (
    OperationResult,
    check_destination,
    controlled_errors,
    range_errors_with_total,
)
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.operations import build_rotate_plan


@dataclass(frozen=True)
class RotateRequest:
    """``angle`` se valida en el dominio (por eso es ``object``); ``range_text=None`` = todo."""

    source: Path
    destination: Path
    angle: object
    range_text: str | None = None
    overwrite: bool = False


class RotatePages:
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
        self, request: RotateRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        info = self._validator.execute(request.source)
        with controlled_errors():
            with self._engine.open(request.source) as doc:
                current = [
                    self._engine.page_rotation(doc, index) for index in range(info.page_count)
                ]
                with range_errors_with_total(info.page_count):
                    plan = build_rotate_plan(request.angle, request.range_text, current)
                check_destination(
                    self._files,
                    request.destination,
                    [request.source],
                    self._config.max_path_length,
                    overwrite=request.overwrite,
                )
                size = self._files.stat_input(request.source).size_bytes
                with self._files.begin_write(request.destination, size) as pending:
                    self._engine.set_rotations(
                        doc, plan.new_rotations, pending.temp_path, progress, token
                    )
                    final = pending.commit(token)
        return OperationResult((final,), (info.page_count,))