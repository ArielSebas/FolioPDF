"""Extraer páginas de un PDF a un PDF nuevo."""
from __future__ import annotations

from collections.abc import Sequence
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
from domain.operations import build_extract_plan
from domain.page_blocks import build_extract_plan_from_pages


@dataclass(frozen=True)
class PageSelectionRequest:
    """Origen, destino y rango humano (base 1). Sirve para extraer y para eliminar."""

    source: Path
    destination: Path
    range_text: str
    overwrite: bool = False
    pages: tuple[int, ...] | None = None
    """Solo Extraer: páginas (base 0) en el orden exacto del PDF final. Si se indica, tiene
    prioridad sobre ``range_text``. Eliminar la ignora."""


class PageWriter:
    """Escribe en el destino las páginas ``indices`` del origen mediante un temporal."""

    def __init__(
        self,
        engine: PdfEnginePort,
        files: FileStorePort,
        config: AppConfig,
    ) -> None:
        self._engine = engine
        self._files = files
        self._config = config

    def write(
        self,
        request: PageSelectionRequest,
        indices: Sequence[int],
        size_bytes: int,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> OperationResult:
        check_destination(
            self._files,
            request.destination,
            [request.source],
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        with controlled_errors():
            with self._files.begin_write(request.destination, size_bytes) as pending:
                with self._engine.open(request.source) as doc:
                    self._engine.extract_pages(doc, indices, pending.temp_path, progress, token)
                final = pending.commit(token)
        return OperationResult((final,), (len(indices),))


class ExtractPages:
    def __init__(
        self,
        validator: ValidateInputFile,
        engine: PdfEnginePort,
        files: FileStorePort,
        config: AppConfig,
    ) -> None:
        self._validator = validator
        self._files = files
        self._writer = PageWriter(engine, files, config)

    def execute(
        self,
        request: PageSelectionRequest,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> OperationResult:
        info = self._validator.execute(request.source)
        if request.pages is not None:
            plan = build_extract_plan_from_pages(request.pages, info.page_count)
        else:
            with range_errors_with_total(info.page_count):
                plan = build_extract_plan(request.range_text, info.page_count)
        size = self._files.stat_input(request.source).size_bytes
        return self._writer.write(request, plan.indices, size, progress, token)