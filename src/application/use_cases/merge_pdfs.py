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
from application.use_cases.common import OperationResult, check_destination, controlled_errors
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import (
    EncryptedMergeNotAllowedError,
    FolioError,
    InvalidMergeCountError,
    MergeVerificationError,
    PasswordProtectedError,
)
from domain.operations import MIN_MERGE_FILES, build_merge_plan


@dataclass(frozen=True)
class MergeRequest:
    sources: Sequence[Path]
    destination: Path
    overwrite: bool = False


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
        infos = self._validate_all(sources)
        check_destination(
            self._files,
            request.destination,
            sources,
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        plan = build_merge_plan(sources, [info.page_count for info in infos], maximum)
        with controlled_errors():
            estimated = sum(self._files.stat_input(path).size_bytes for path in sources)
            with self._files.begin_write(request.destination, estimated) as pending:
                self._engine.merge(plan.sources, pending.temp_path, progress, token)
                if self._engine.inspect(pending.temp_path).page_count != plan.expected_pages:
                    pending.discard()
                    raise MergeVerificationError
                final = pending.commit(token)
        return OperationResult((final,), (plan.expected_pages,))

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