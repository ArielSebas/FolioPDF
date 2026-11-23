"""Eliminar páginas: genera un PDF nuevo con las páginas que se conservan."""
from __future__ import annotations

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult, range_errors_with_total
from application.use_cases.extract_pages import PageSelectionRequest, PageWriter
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.operations import build_delete_plan


class DeletePages:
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
        with range_errors_with_total(info.page_count):
            plan = build_delete_plan(request.range_text, info.page_count)
        size = self._files.stat_input(request.source).size_bytes
        return self._writer.write(request, plan.kept, size, progress, token)