"""Crear un PDF con texto buscable: OCR de las páginas escaneadas sobre el PDF original."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.ocr_engine import OcrEnginePort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import (
    OperationResult,
    check_destination,
    controlled_errors,
    range_errors_with_total,
)
from application.use_cases.ocr_pipeline import OcrPipeline, PipelineProgress
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import NoScannedPagesError
from domain.ocr_selection import OcrMode, select_pages_for_ocr
from domain.page_range import parse_page_ranges

STAGE_WRITE = "Creando PDF buscable"


@dataclass(frozen=True)
class SearchableRequest:
    """``range_text=None`` revisa todo el documento; con un rango solo esas páginas pasan por
    OCR y el resto se conserva tal cual (el PDF final mantiene todas las páginas y su orden).
    ``continue_without_scanned=True`` es el "Continuar" del aviso de documento sin
    páginas escaneadas: se genera una copia con todas las páginas sin cambios."""

    source: Path
    destination: Path
    continue_without_scanned: bool = False
    overwrite: bool = False
    range_text: str | None = None


class MakeSearchablePdf:
    """Si el OCR no está disponible o falla, lanza el error sin ofrecer "Continuar sin OCR"
    (``offered_ocr_fallbacks(MAKE_SEARCHABLE)`` solo permite cancelar)."""

    def __init__(
        self,
        validator: ValidateInputFile,
        engine: PdfEnginePort,
        ocr: OcrEnginePort,
        files: FileStorePort,
        config: AppConfig,
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._files = files
        self._config = config
        self._pipeline = OcrPipeline(engine, ocr, files, config)

    def execute(
        self, request: SearchableRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        info = self._validator.execute(request.source)
        check_destination(
            self._files,
            request.destination,
            [request.source],
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        with range_errors_with_total(info.page_count):
            indices = (
                list(range(info.page_count))
                if request.range_text is None
                else parse_page_ranges(request.range_text, info.page_count)
            )
        tracker = PipelineProgress(progress, len(indices), 0)
        size = self._files.stat_input(request.source).size_bytes
        with controlled_errors():
            with self._engine.open(request.source) as doc:
                classes = self._pipeline.classify(doc, indices, tracker, token)
                scanned = select_pages_for_ocr(OcrMode.AUTO, classes)
                if not scanned and not request.continue_without_scanned:
                    raise NoScannedPagesError
                layers = self._pipeline.recognize(doc, scanned, tracker, token)
                tracker.set_final_units(len(layers))
                with self._files.begin_write(request.destination, size) as pending:
                    self._engine.overlay_text_layer(
                        doc, layers, pending.temp_path, tracker.final_callback(), token
                    )
                    final = pending.commit(token)
        return OperationResult((final,), (info.page_count,))