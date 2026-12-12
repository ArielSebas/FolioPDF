"""Unir varios PDFs en uno nuevo, sin tocar los originales."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.input_problems import InputProblemsError
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort, PdfInfo
from application.progress import ProgressCallback
from application.use_cases.common import (
    OperationResult,
    check_destination,
    controlled_errors,
    range_errors_with_total,
)
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import (
    EncryptedMergeNotAllowedError,
    FolioError,
    InvalidMergeCountError,
    LimitExceededError,
    MergeVerificationError,
    PasswordProtectedError,
)
from domain.file_policy import LIMIT_KIND_PAGES
from domain.operations import MIN_MERGE_FILES, build_extract_plan, build_merge_plan
from domain.page_blocks import build_extract_plan_from_pages


@dataclass(frozen=True)
class MergeRequest:
    sources: Sequence[Path]
    destination: Path
    overwrite: bool = False
    page_selections: Sequence[tuple[int, ...] | None] | None = None
    """Por archivo: páginas base 0 en el orden exacto, o ``None`` para todas. Tiene prioridad sobre
    ``range_texts`` en el mismo archivo."""
    range_texts: Sequence[str | None] | None = None
    """Por archivo: rango humano base 1 («1-3, 5»), o ``None`` para todas."""


class MergePdfs:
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
        self, request: MergeRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        sources = list(request.sources)
        maximum = self._config.max_merge_files
        if not MIN_MERGE_FILES <= len(sources) <= maximum:
            raise InvalidMergeCountError(len(sources), MIN_MERGE_FILES, maximum)
        for name, chosen in (
            ("page_selections", request.page_selections),
            ("range_texts", request.range_texts),
        ):
            if chosen is not None and len(chosen) != len(sources):
                raise ValueError(f"{name} y sources deben tener la misma longitud")
        infos = self._validate_all(sources)
        selections = self._resolve_selections(request, infos)
        check_destination(
            self._files,
            request.destination,
            sources,
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        counts = [
            info.page_count if chosen is None else len(chosen)
            for info, chosen in zip(infos, selections, strict=True)
        ]
        plan = build_merge_plan(sources, counts, maximum)
        if plan.expected_pages > self._config.max_pages:
            raise LimitExceededError(
                request.destination.name, LIMIT_KIND_PAGES, self._config.max_pages
            )
        engine_selections = None if all(chosen is None for chosen in selections) else selections
        with controlled_errors():
            estimated = sum(self._files.stat_input(path).size_bytes for path in sources)
            with self._files.begin_write(request.destination, estimated) as pending:
                if engine_selections is None:
                    self._engine.merge(plan.sources, pending.temp_path, progress, token)
                else:
                    self._engine.merge(
                        plan.sources,
                        pending.temp_path,
                        progress,
                        token,
                        page_selections=engine_selections,
                    )
                if self._engine.inspect(pending.temp_path).page_count != plan.expected_pages:
                    pending.discard()
                    raise MergeVerificationError
                final = pending.commit(token)
        return OperationResult((final,), (plan.expected_pages,))

    @staticmethod
    def _resolve_selections(
        request: MergeRequest, infos: Sequence[PdfInfo]
    ) -> list[tuple[int, ...] | None]:
        """Páginas efectivas de cada archivo (base 0) o ``None`` si entra completo."""
        resolved: list[tuple[int, ...] | None] = []
        for index, info in enumerate(infos):
            pages = request.page_selections[index] if request.page_selections is not None else None
            text = request.range_texts[index] if request.range_texts is not None else None
            if pages is not None:
                resolved.append(build_extract_plan_from_pages(pages, info.page_count).indices)
            elif text is not None:
                with range_errors_with_total(info.page_count):
                    resolved.append(build_extract_plan(text, info.page_count).indices)
            else:
                resolved.append(None)
        return resolved

    def _validate_all(self, sources: Sequence[Path]) -> list[PdfInfo]:
        """Valida todos antes de escribir y reúne el problema de cada archivo.

        Un PDF cifrado se rechaza siempre (aunque la sesión recuerde su contraseña o solo tenga
        restricciones de permisos): hay que usar antes «Quitar contraseña»."""
        infos: list[PdfInfo] = []
        problems: list[FolioError] = []
        for path in sources:
            try:
                info = self._validator.execute(path)
            except PasswordProtectedError:
                problems.append(EncryptedMergeNotAllowedError(path.name))
            except FolioError as error:
                problems.append(error)
            else:
                if info.is_encrypted or info.uses_encryption:
                    problems.append(EncryptedMergeNotAllowedError(path.name))
                else:
                    infos.append(info)
        if problems:
            raise InputProblemsError(problems)
        return infos