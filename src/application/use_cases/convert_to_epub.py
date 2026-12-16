"""Convertir un PDF (o un rango) a un libro EPUB, con OCR híbrido para las páginas escaneadas."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.epub_converter import EpubConverterPort, epub_progress_units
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
from domain.config import AppConfig, is_network_path
from domain.errors import PathInvalidError
from domain.ocr_selection import OcrMode, select_pages_for_ocr
from domain.page_range import parse_page_ranges
from domain.paths import PathProblem
from domain.pdf_to_epub import PdfToEpubOptions
from domain.scan_policy import PageClass


@dataclass(frozen=True)
class EpubRequest:
    """``range_text=None`` convierte todo el documento.
    ``completed_without_ocr=True`` es el reintento tras "Continuar sin OCR": fuerza ``DISABLED``
    y añade el aviso final de que no hubo reconocimiento de texto.
    ``skip_ocr_pages`` son índices base 0 de páginas que no reciben OCR (por ejemplo, una foto);
    es una decisión explícita y no genera el aviso de "páginas escaneadas sin texto".
    """

    source: Path
    destination: Path
    range_text: str | None = None
    mode: OcrMode = OcrMode.AUTO
    completed_without_ocr: bool = False
    overwrite: bool = False
    skip_ocr_pages: frozenset[int] = frozenset()
    options: PdfToEpubOptions = PdfToEpubOptions()


class ConvertToEpub:
    def __init__(
        self,
        validator: ValidateInputFile,
        engine: PdfEnginePort,
        ocr: OcrEnginePort,
        converter: EpubConverterPort,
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
        self, request: EpubRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        token.raise_if_cancelled()
        for path in (request.source, request.destination):
            if is_network_path(str(path)):
                raise PathInvalidError(PathProblem.NETWORK_PATH)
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
        # Una unidad más espera a que el archivo quede confirmado en disco: el 100 % solo llega
        # al terminar de guardar.
        tracker = PipelineProgress(
            progress, len(indices), epub_progress_units(len(indices)) + 1
        )
        size = self._files.stat_input(request.source).size_bytes
        # El archivo que se lee puede ser un temporal de OCR: el título de respaldo sale del PDF original.
        options = replace(
            request.options,
            fallback_title=request.options.fallback_title or request.source.stem,
        )
        notices: list[ResultNotice] = []
        with controlled_errors():
            with self._engine.open(request.source) as doc:
                classes = self._pipeline.classify(doc, indices, tracker, token)
                if request.completed_without_ocr:
                    notices.append(ResultNotice.COMPLETED_WITHOUT_OCR)
                elif mode is OcrMode.DISABLED and PageClass.SCANNED in classes.values():
                    notices.append(ResultNotice.SCANNED_PAGES_WITHOUT_TEXT)
                ocr_pages = select_pages_for_ocr(mode, classes, request.skip_ocr_pages)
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
                            ocr_pdf,
                            request,
                            options,
                            indices,
                            size,
                            tracker,
                            token,
                            frozenset(layers),
                        )
                else:
                    final = self._convert(
                        request.source, request, options, indices, size, tracker, token
                    )
        tracker.complete()
        return OperationResult((final,), (len(indices),), tuple(notices))

    def _convert(
        self,
        source: Path,
        request: EpubRequest,
        options: PdfToEpubOptions,
        indices: list[int],
        size: int,
        tracker: PipelineProgress,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> Path:
        with self._files.begin_write(request.destination, size) as pending:
            self._converter.convert(
                source,
                pending.temp_path,
                indices,
                options,
                tracker.final_callback(),
                token,
                ocr_pages,
            )
            return pending.commit(token)