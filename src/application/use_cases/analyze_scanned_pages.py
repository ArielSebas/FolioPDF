"""Averigua qué páginas de un PDF son escaneadas, antes de pedir las opciones de PDF a Word."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import controlled_errors
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.progress import ProgressUpdate
from domain.scan_policy import PageClass, ScanDetectionPolicy

STAGE_ANALYSIS = "Analizando páginas"


@dataclass(frozen=True)
class ScanAnalysisRequest:
    source: Path


@dataclass(frozen=True)
class ScanAnalysis:
    """``scanned_pages`` son índices base 0, ordenados, de todo el documento."""

    page_count: int
    scanned_pages: tuple[int, ...]


class AnalyzeScannedPages:
    """Clasifica cada página con ``ScanDetectionPolicy``. Solo lee: no escribe ningún archivo."""

    def __init__(self, validator: ValidateInputFile, engine: PdfEnginePort, config: AppConfig) -> None:
        self._validator = validator
        self._engine = engine
        self._policy = ScanDetectionPolicy(config.text_threshold)

    def execute(
        self, request: ScanAnalysisRequest, progress: ProgressCallback, token: CancellationToken
    ) -> ScanAnalysis:
        info = self._validator.execute(request.source)
        scanned: list[int] = []
        with controlled_errors():
            with self._engine.open(request.source) as doc:
                for index in range(info.page_count):
                    token.raise_if_cancelled()
                    metrics = self._engine.page_metrics(doc, index)
                    if self._policy.classify(metrics) is PageClass.SCANNED:
                        scanned.append(index)
                    done = index + 1
                    progress(ProgressUpdate.of(done, info.page_count, STAGE_ANALYSIS, done, info.page_count))
        return ScanAnalysis(page_count=info.page_count, scanned_pages=tuple(scanned))
