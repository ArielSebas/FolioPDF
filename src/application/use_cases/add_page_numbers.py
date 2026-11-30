"""Numerar las páginas de un PDF en un archivo nuevo, sin tocar el original."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import (
    check_destination,
    controlled_errors,
    range_errors_with_total,
)
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.page_numbers import PageNumberOptions, PageNumberResult, build_page_number_plan


@dataclass(frozen=True)
class PageNumbersRequest:
    source: Path
    destination: Path
    options: PageNumberOptions
    overwrite: bool = False


class AddPageNumbersUseCase:
    """Escribe en un temporal junto al destino y lo confirma al final (escritura atómica).

    Si el PDF de origen tiene contraseña, debe haberse abierto antes con ella (la sesión la
    recuerda en memoria): se lee con esa contraseña y la copia se guarda sin ella. Un rango
    inválido o fuera de límites falla antes de crear nada. Cancelar o fallar descarta el
    temporal y no deja ningún archivo.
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
        self, request: PageNumbersRequest, progress: ProgressCallback, token: CancellationToken
    ) -> PageNumberResult:
        info = self._validator.execute(request.source)
        with range_errors_with_total(info.page_count):
            plan = build_page_number_plan(request.options, info.page_count)
        check_destination(
            self._files,
            request.destination,
            [request.source],
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        with controlled_errors():
            size_bytes = self._files.stat_input(request.source).size_bytes
            with self._engine.open(request.source) as doc:
                with self._files.begin_write(request.destination, size_bytes) as pending:
                    self._engine.add_page_numbers(doc, plan, pending.temp_path, progress, token)
                    final = pending.commit(token)
        return PageNumberResult(
            output_path=final, pages_numbered=len(plan.stamps), total_pages=info.page_count
        )
