"""Convertir un PDF (o un rango) a Word, con OCR híbrido para las páginas escaneadas."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.docx_converter import DocxConverterPort, docx_progress_units
from application.ports.file_store import FileStorePort
from application.ports.ocr_engine import OcrEnginePort
from application.ports.pdf_engine import PdfEnginePort, TextLayerStyle
from application.progress import ProgressCallback
from application.use_cases.common import (
    OperationResult,
    ResultNotice,
    check_destination,
    controlled_errors,
    range_errors_with_total,
)
from application.use_cases.ocr_pipeline import OcrPipeline, PipelineProgress
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.ocr_selection import OcrMode, select_pages_for_ocr
from domain.page_range import parse_page_ranges
from domain.scan_policy import PageClass

STAGE_CONVERT = "Convirtiendo a Word"


@dataclass(frozen=True)
class WordRequest:
    """``range_text=None`` convierte todo el documento.

    ``completed_without_ocr=True`` es el reintento tras "Continuar sin OCR": fuerza ``DISABLED``
    y añade el aviso final de que no hubo reconocimiento de texto.
    ``keep_as_image`` son índices base 0 de páginas que no reciben OCR y llegan al Word como
    imagen original (por ejemplo, una cédula o una foto). Es una decisión explícita: no genera
    el aviso de "páginas escaneadas sin texto".
    """

    source: Path
    destination: Path
    range_text: str | None = None
    mode: OcrMode = OcrMode.AUTO
    completed_without_ocr: bool = False
    overwrite: bool = False
    keep_as_image: frozenset[int] = frozenset()


class ConvertToWord:
    def __init__(
        self,
        validator: ValidateInputFile,
        engine: PdfEnginePort,
        ocr: OcrEnginePort,
        converter: DocxConverterPort,
        files: FileStorePort,
        config: AppConfig,
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._converter = converter
        self._files = files
        self._config = config
        self._pipeline = OcrPipeline(engine, ocr, files, config)

    def execute(
        self, request: WordRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        info = self._validator.execute(request.source)
        with range_errors_with_total(info.page_count):
            indices = (
                list(range(info.page_count))
                if request.range_text is None
                else parse_page_ranges(request.range_text, info.page_count)
            )
        check_destination(
            self._files,
            request.destination,
            [request.source],
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        mode = OcrMode.DISABLED if request.completed_without_ocr else request.mode
        # El conversor informa ``docx_progress_units``; una unidad más espera a que el archivo
        # quede confirmado en disco, de modo que el 100 % solo llegue al terminar de guardar.
        tracker = PipelineProgress(progress, len(indices), docx_progress_units(len(indices)) + 1)
        size = self._files.stat_input(request.source).size_bytes
        notices: list[ResultNotice] = []
        with controlled_errors():
            with self._engine.open(request.source) as doc:
                classes = self._pipeline.classify(doc, indices, tracker, token)
                if request.completed_without_ocr:
                    notices.append(ResultNotice.COMPLETED_WITHOUT_OCR)
                elif mode is OcrMode.DISABLED and PageClass.SCANNED in classes.values():
                    notices.append(ResultNotice.SCANNED_PAGES_MAY_BE_IMAGES)
                ocr_pages = select_pages_for_ocr(mode, classes, request.keep_as_image)
                layers = self._pipeline.recognize(doc, ocr_pages, tracker, token)
                tracker.set_overlay_units(len(layers))
                if layers:
                    with self._pipeline.text_layer_pdf(
                        doc,
                        layers,
                        token,
                        TextLayerStyle.VISIBLE_REPLACING_IMAGE,
                        tracker.overlay_callback(),
                    ) as ocr_pdf:
                        final = self._convert(
                            ocr_pdf, request, indices, size, tracker, token, frozenset(layers)
                        )
                else:
                    final = self._convert(request.source, request, indices, size, tracker, token)
        tracker.complete()
        return OperationResult((final,), (len(indices),), tuple(notices))

    def _convert(
        self,
        source: Path,
        request: WordRequest,
        indices: list[int],
        size: int,
        tracker: PipelineProgress,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> Path:
        with self._files.begin_write(request.destination, size) as pending:
            self._converter.convert(
                source, pending.temp_path, indices, tracker.final_callback(), token, ocr_pages
            )
            return pending.commit(token)