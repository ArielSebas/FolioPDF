"""Estimar el peso real que tendría un PDF comprimido, sin dejar nada en disco."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import controlled_errors
from application.use_cases.validate_input import ValidateInputFile
from domain.compression import (
    DEFAULT_COMPRESSION_LEVEL,
    MAX_SEARCH_STRENGTH,
    CompressionEstimate,
    TargetSearchResult,
    TargetSearchStatus,
    next_strength_to_probe,
    resolve_choice,
)
from domain.errors import InvalidTargetSizeError
from domain.progress import MonotonicProgress, ProgressUpdate

_SUFFIX = ".pdf"
MAX_PROBES = 8  # mediciones reales como máximo en una búsqueda de peso objetivo
_PERCENT_UNITS = 100


def _ignore_progress(update: ProgressUpdate) -> None:
    return None


@dataclass(frozen=True)
class EstimateRequest:
    """Misma elección que ``CompressRequest``: nivel o intensidad personalizada."""

    source: Path
    level: object = DEFAULT_COMPRESSION_LEVEL
    custom_strength: object | None = None


class EstimatePdfCompressionUseCase:
    """Comprime de verdad hacia un temporal efímero propio, mide su tamaño y lo borra siempre
    (éxito, cancelación o error). Solo devuelve tamaños: la interfaz nunca ve la ruta."""

    def __init__(
        self, validator: ValidateInputFile, engine: PdfEnginePort, files: FileStorePort
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._files = files

    def execute(
        self,
        request: EstimateRequest,
        token: CancellationToken,
        progress: ProgressCallback | None = None,
    ) -> CompressionEstimate:
        report = progress if progress is not None else _ignore_progress
        level, strength = resolve_choice(request.level, request.custom_strength)
        self._validator.execute(request.source)
        token.raise_if_cancelled()
        with controlled_errors():
            original_bytes = self._files.stat_input(request.source).size_bytes
            with self._files.make_scratch_temp(_SUFFIX) as scratch:
                # Al salir del ``with`` (con o sin error) el temporal se borra de inmediato.
                self._engine.compress(request.source, scratch.path, level, report, token, strength)
                estimated_bytes = self._files.stat_input(scratch.path).size_bytes
        return CompressionEstimate(original_bytes, estimated_bytes)


def _probe_progress(
    report: ProgressCallback, monotonic: MonotonicProgress, probe: int, total_units: int
) -> ProgressCallback:
    """Reenvía el avance de la medición ``probe`` (1..MAX_PROBES) como avance de toda la búsqueda:
    el porcentaje nunca retrocede y ``step_done``/``step_total`` indican la prueba actual."""

    def forward(update: ProgressUpdate) -> None:
        done = min(total_units, (probe - 1) * _PERCENT_UNITS + update.percent)
        report(monotonic.report(done, total_units, update.stage, probe, MAX_PROBES))

    return forward


@dataclass(frozen=True)
class TargetRequest:
    """Busca la menor intensidad personalizada cuyo peso real sea ``<= target_bytes``.

    ``known`` son estimaciones ya calculadas (intensidad -> estimación) que no se repiten."""

    source: Path
    target_bytes: int
    known: Mapping[int, CompressionEstimate] = field(default_factory=dict)


class FindTargetStrengthUseCase:
    """Búsqueda binaria sobre ``EstimatePdfCompressionUseCase`` (máximo 8 mediciones reales).

    Falla rápido: si el original ya cumple no comprime nada y si ni al 100 % se llega al
    objetivo se detiene tras esa única medición. Cada medición usa un temporal que se borra de
    inmediato, así que nunca queda nada en disco (éxito, cancelación o error)."""

    def __init__(
        self,
        validator: ValidateInputFile,
        files: FileStorePort,
        estimator: EstimatePdfCompressionUseCase,
    ) -> None:
        self._validator = validator
        self._files = files
        self._estimator = estimator

    def execute(
        self,
        request: TargetRequest,
        token: CancellationToken,
        progress: ProgressCallback | None = None,
    ) -> TargetSearchResult:
        report = progress if progress is not None else _ignore_progress
        if request.target_bytes < 1:
            raise InvalidTargetSizeError(str(request.target_bytes))
        self._validator.execute(request.source)
        token.raise_if_cancelled()
        with controlled_errors():
            original = self._files.stat_input(request.source).size_bytes
        if request.target_bytes >= original:
            return TargetSearchResult(
                TargetSearchStatus.ALREADY_FITS,
                request.target_bytes,
                CompressionEstimate(original, original),
            )
        probes: dict[int, CompressionEstimate] = {
            s: e for s, e in request.known.items() if e.original_bytes == original
        }
        monotonic = MonotonicProgress()
        total_units = MAX_PROBES * _PERCENT_UNITS
        measured = 0
        while True:
            sizes = {s: e.estimated_bytes for s, e in probes.items()}
            strength = next_strength_to_probe(sizes, request.target_bytes)
            if strength is None:
                break
            token.raise_if_cancelled()
            measured += 1
            probes[strength] = self._estimator.execute(
                EstimateRequest(request.source, custom_strength=strength),
                token,
                _probe_progress(report, monotonic, min(measured, MAX_PROBES), total_units),
            )
        sizes = {s: e.estimated_bytes for s, e in probes.items()}
        if sizes[MAX_SEARCH_STRENGTH] > request.target_bytes:
            return TargetSearchResult(
                TargetSearchStatus.UNREACHABLE,
                request.target_bytes,
                probes[MAX_SEARCH_STRENGTH],
                probes=probes,
            )
        chosen = min(s for s, size in sizes.items() if size <= request.target_bytes)
        return TargetSearchResult(
            TargetSearchStatus.FOUND, request.target_bytes, probes[chosen], chosen, probes
        )
