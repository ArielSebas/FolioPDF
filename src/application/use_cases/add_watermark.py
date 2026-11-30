"""Agregar una marca de agua de texto a un PDF en un archivo nuevo, sin tocar el original."""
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
from domain.watermark import WatermarkOptions, WatermarkResult, build_watermark_plan


@dataclass(frozen=True)
class WatermarkRequest:
    source: Path
    destination: Path
    options: WatermarkOptions
    overwrite: bool = False


class AddWatermarkUseCase:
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
        self, request: WatermarkRequest, progress: ProgressCallback, token: CancellationToken
    ) -> WatermarkResult:
        info = self._validator.execute(request.source)
        with range_errors_with_total(info.page_count):
            plan = build_watermark_plan(request.options, info.page_count)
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
                    self._engine.add_watermark(doc, plan, pending.temp_path, progress, token)
                    final = pending.commit(token)
        return WatermarkResult(
            output_path=final, pages_marked=len(plan.pages), total_pages=info.page_count
        )
