"""Orquestador de OCR compartido por ``ConvertToWord`` y ``MakeSearchablePdf``."""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.ocr_engine import OcrEnginePort, OcrPageResult
from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort, TextLayerStyle
from application.progress import ProgressCallback
from domain.config import AppConfig
from domain.errors import OcrPageError, OcrUnavailableError
from domain.images import POINTS_PER_INCH, check_render_limit
from domain.progress import MonotonicProgress, ProgressUpdate
from domain.scan_policy import PageClass, ScanDetectionPolicy

STAGE_ANALYSIS = "Analizando páginas"
STAGE_OCR = "Reconociendo texto"
STAGE_OVERLAY = "Preparando el texto reconocido"
STAGE_DONE = "Listo"


class PipelineProgress:
    """Progreso por tramos (análisis, OCR, texto reconocido y paso final) con porcentaje
    que no retrocede.

    El total empieza sin páginas de OCR y se corrige al saber cuántas son
    (``set_ocr_units``); ``MonotonicProgress`` evita que el porcentaje baje. Cada actualización
    lleva también el avance dentro de la etapa (``step_done`` de ``step_total``).

    Quien necesite que el 100 % llegue solo tras un último paso (por ejemplo, confirmar la
    escritura del archivo) incluye esa unidad en ``final_units`` y llama a ``complete``.
    """

    def __init__(self, progress: ProgressCallback, analysis_units: int, final_units: int) -> None:
        self._progress = progress
        self._monotonic = MonotonicProgress()
        self._analysis = analysis_units
        self._ocr = 0
        self._overlay = 0
        self._final = final_units

    @property
    def total_units(self) -> int:
        return max(1, self._analysis + self._ocr + self._overlay + self._final)

    def set_ocr_units(self, units: int) -> None:
        self._ocr = units

    def set_overlay_units(self, units: int) -> None:
        self._overlay = units

    def set_final_units(self, units: int) -> None:
        self._final = units

    def report(
        self,
        done_units: int,
        stage: str,
        step_done: int | None = None,
        step_total: int | None = None,
    ) -> None:
        done = min(max(done_units, 0), self.total_units)
        self._progress(self._monotonic.report(done, self.total_units, stage, step_done, step_total))

    def analysis_done(self, pages: int) -> None:
        self.report(pages, STAGE_ANALYSIS, pages, max(self._analysis, pages, 1))

    def ocr_done(self, pages: int) -> None:
        self.report(self._analysis + pages, STAGE_OCR, pages, max(self._ocr, pages, 1))

    def overlay_callback(self) -> ProgressCallback:
        """Callback para escribir el texto reconocido en el PDF temporal (un paso por página)."""
        offset = self._analysis + self._ocr

        def report(update: ProgressUpdate) -> None:
            self.report(
                offset + update.done_units, STAGE_OVERLAY, update.done_units, update.total_units
            )

        return report

    def final_callback(self) -> ProgressCallback:
        """Callback para el paso final; suma el avance del adaptador a los tramos previos."""
        return self._mapped(self._analysis + self._ocr + self._overlay)

    def complete(self) -> None:
        """Informa el 100 %: se llama solo cuando el resultado ya quedó escrito."""
        self.report(self.total_units, STAGE_DONE)

    def _mapped(self, offset: int) -> ProgressCallback:
        def report(update: ProgressUpdate) -> None:
            self.report(offset + update.done_units, update.stage, update.step_done, update.step_total)

        return report


class OcrPipeline:
    """Clasifica páginas, aplica OCR y genera el PDF temporal con capa de texto."""

    def __init__(
        self,
        engine: PdfEnginePort,
        ocr: OcrEnginePort,
        files: FileStorePort,
        config: AppConfig,
    ) -> None:
        self._engine = engine
        self._ocr = ocr
        self._files = files
        self._config = config
        self._policy = ScanDetectionPolicy(config.text_threshold)

    def classify(
        self,
        doc: PdfDocumentHandle,
        indices: Sequence[int],
        progress: PipelineProgress,
        token: CancellationToken,
    ) -> dict[int, PageClass]:
        classes: dict[int, PageClass] = {}
        for done, index in enumerate(indices, start=1):
            token.raise_if_cancelled()
            classes[index] = self._policy.classify(self._engine.page_metrics(doc, index))
            progress.analysis_done(done)
        return classes

    def recognize(
        self,
        doc: PdfDocumentHandle,
        pages: Sequence[int],
        progress: PipelineProgress,
        token: CancellationToken,
    ) -> dict[int, OcrPageResult]:
        """OCR de ``pages``. Sin páginas no consulta al motor. El primer fallo detiene todo."""
        progress.set_ocr_units(len(pages))
        if not pages:
            return {}
        # Antes de gastar tiempo en las primeras páginas: una página enorme se rechaza de inmediato.
        scale = self._config.ocr_dpi / POINTS_PER_INCH
        for index in pages:
            width_pt, height_pt = self._engine.page_size_pt(doc, index)
            check_render_limit(width_pt, height_pt, scale, self._config.max_render_pixels, index + 1)
        progress.ocr_done(0)  # la etapa se ve desde el inicio, antes de terminar la primera página
        availability = self._ocr.check_availability(self._config.ocr_check_timeout_s)
        if not availability.available:
            raise OcrUnavailableError
        layers: dict[int, OcrPageResult] = {}
        for done, index in enumerate(pages, start=1):
            token.raise_if_cancelled()
            png = self._engine.render_page_png(doc, index, self._config.ocr_dpi)
            try:
                layers[index] = self._ocr.recognize_page(
                    png,
                    index,
                    self._config.ocr_dpi,
                    self._config.ocr_languages,
                    self._config.ocr_page_timeout_s,
                    token,
                )
            except OcrPageError as error:
                raise OcrPageError(index + 1, error.cause) from error
            progress.ocr_done(done)
        return layers

    @contextmanager
    def text_layer_pdf(
        self,
        doc: PdfDocumentHandle,
        layers: Mapping[int, OcrPageResult],
        token: CancellationToken,
        style: TextLayerStyle = TextLayerStyle.INVISIBLE,
        progress: ProgressCallback | None = None,
    ) -> Iterator[Path]:
        """PDF temporal (``PDF_Temporal_OCR``) con la capa de texto; se borra al salir."""
        with self._files.make_ocr_temp(".pdf") as temp:
            self._engine.overlay_text_layer(
                doc, layers, temp.path, progress or _ignore_progress, token, style
            )
            yield temp.path


def _ignore_progress(update: ProgressUpdate) -> None:
    return None