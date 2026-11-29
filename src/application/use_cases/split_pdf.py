"""Cortar un PDF en varios, uno por rango, dentro de una carpeta nueva."""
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
    controlled_errors,
    range_errors_with_total,
    scaled_progress,
    unique_folder_name,
)
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.operations import build_split_plan
from domain.page_blocks import build_split_plan_from_blocks
from domain.paths import validate_windows_path

MIN_NUMBER_DIGITS = 3


@dataclass(frozen=True)
class SplitRequest:
    """``output_parent`` es la carpeta donde se crea la carpeta nueva con los resultados."""

    source: Path
    output_parent: Path
    range_texts: Sequence[str] = ()
    blocks: tuple[tuple[int, ...], ...] | None = None
    """Páginas (base 0) de cada PDF, en el orden exacto elegido. Si se indica, tiene prioridad
    sobre ``range_texts``."""


class SplitPdf:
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
        self, request: SplitRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        info = self._validator.execute(request.source)
        if request.blocks is not None:
            plan = build_split_plan_from_blocks(request.blocks, info.page_count)
        else:
            with range_errors_with_total(info.page_count):
                plan = build_split_plan(list(request.range_texts), info.page_count)
        folder_name = unique_folder_name(
            request.source.stem, "cortado", self._files.list_names(request.output_parent)
        )
        final_dir = request.output_parent / folder_name
        validate_windows_path(str(final_dir), self._config.max_path_length)
        digits = max(MIN_NUMBER_DIGITS, len(str(len(plan.groups))))
        names = [
            f"{request.source.stem}_{number:0{digits}d}.pdf"
            for number in range(1, len(plan.groups) + 1)
        ]
        total_units = sum(len(group) for group in plan.groups)
        size = self._files.stat_input(request.source).size_bytes
        with controlled_errors():
            with self._files.begin_write_dir(final_dir, size * len(plan.groups)) as pending:
                offset = 0
                with self._engine.open(request.source) as doc:
                    for name, group in zip(names, plan.groups, strict=True):
                        token.raise_if_cancelled()
                        self._engine.extract_pages(
                            doc,
                            group,
                            pending.temp_path / name,
                            scaled_progress(progress, offset, total_units),
                            token,
                        )
                        offset += len(group)
                committed = pending.commit(token)
        return OperationResult(
            tuple(committed / name for name in names),
            tuple(len(group) for group in plan.groups),
        )