"""Insertar páginas de otros PDFs e imágenes en un PDF base, en un PDF nuevo (Nivel 1)."""
from __future__ import annotations

from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.image_converter import ImageConverterPort
from application.ports.pdf_engine import PdfEnginePort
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
    EncryptedInsertNotAllowedError,
    InputUnreadableError,
    InvalidImageCountError,
    LimitExceededError,
    MergeVerificationError,
    NoPagesSelectedError,
    PasswordProtectedError,
)
from domain.file_policy import LIMIT_KIND_SIZE, InputProblem
from domain.insert_pages import InsertPlacement, build_multi_insert_plan
from domain.operations import build_extract_plan
from domain.page_blocks import build_extract_plan_from_pages
from domain.paths import validate_windows_path

MIN_IMAGES = 1


@dataclass(frozen=True)
class InsertPdfSource:
    """PDF externo. ``pages`` (base 0, orden exacto) tiene prioridad sobre ``range_text``
    (base 1, texto humano); sin ninguno se insertan todas sus páginas."""

    path: Path
    range_text: str | None = None
    pages: tuple[int, ...] | None = None
    placement: InsertPlacement | None = None
    """Posición propia; ``None`` hereda la de la petición."""
    reference_page: int | None = None


@dataclass(frozen=True)
class InsertImageSource:
    """Imagen externa: aporta una página."""

    path: Path
    placement: InsertPlacement | None = None
    """Posición propia; ``None`` hereda la de la petición."""
    reference_page: int | None = None


InsertSource = InsertPdfSource | InsertImageSource


@dataclass(frozen=True)
class InsertPagesRequest:
    base_source: Path
    items: Sequence[InsertSource]
    placement: InsertPlacement
    destination: Path
    reference_page: int | None = None
    """Página base 1 de «antes de» / «después de»."""
    overwrite: bool = False


class InsertPages:
    def __init__(
        self,
        validator: ValidateInputFile,
        engine: PdfEnginePort,
        converter: ImageConverterPort,
        files: FileStorePort,
        config: AppConfig,
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._converter = converter
        self._files = files
        self._config = config

    def execute(
        self, request: InsertPagesRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        items = list(request.items)
        if not items:
            raise NoPagesSelectedError
        # El PDF base puede estar autenticado en la sesión: la copia sale sin contraseña.
        base_info = self._validator.execute(request.base_source)
        images = sum(isinstance(item, InsertImageSource) for item in items)
        if images > self._config.max_images:
            raise InvalidImageCountError(images, MIN_IMAGES, self._config.max_images)
        resolved: list[tuple[InsertSource, tuple[int, ...]]] = []
        for item in items:
            if isinstance(item, InsertPdfSource):
                resolved.append((item, self._validate_pdf(item)))
            else:
                resolved.append((item, self._validate_image(item)))
        plan = build_multi_insert_plan(
            [self._position_of(item, request) for item, _indices in resolved],
            [len(indices) for _item, indices in resolved],
            base_info.page_count,
            max_pages=self._config.max_pages,
            target_name=request.destination.name,
        )
        by_slot: dict[int, list[tuple[InsertSource, tuple[int, ...]]]] = {}
        for entry, slot in zip(resolved, plan.slot_indices, strict=True):
            by_slot.setdefault(slot, []).append(entry)  # mismo hueco: orden relativo original
        external = [item.path for item in items]
        check_destination(
            self._files,
            request.destination,
            [request.base_source, *external],
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        with controlled_errors(), ExitStack() as stack:
            insertions: dict[int, list[tuple[Path, Sequence[int]]]] = {
                slot: self._build_parts(by_slot[slot], stack, progress, token)
                for slot in sorted(by_slot)  # imágenes de huecos distintos nunca se mezclan
            }
            estimated = sum(
                self._files.stat_input(path).size_bytes for path in (request.base_source, *external)
            )
            with self._files.begin_write(request.destination, estimated) as pending:
                with self._engine.open(request.base_source) as doc:
                    self._engine.insert_pages(doc, insertions, pending.temp_path, progress, token)
                if self._engine.inspect(pending.temp_path).page_count != plan.expected_pages:
                    pending.discard()
                    raise MergeVerificationError
                final = pending.commit(token)
        return OperationResult((final,), (plan.expected_pages,))

    @staticmethod
    def _position_of(
        item: InsertSource, request: InsertPagesRequest
    ) -> tuple[InsertPlacement, int | None]:
        """Posición propia del ítem o, si no tiene, la de la petición."""
        if item.placement is not None:
            return item.placement, item.reference_page
        return request.placement, request.reference_page

    def _validate_pdf(self, item: InsertPdfSource) -> tuple[int, ...]:
        """Devuelve las páginas (base 0) que aporta. Un PDF externo cifrado se rechaza siempre."""
        try:
            info = self._validator.execute(item.path)
        except PasswordProtectedError:
            raise EncryptedInsertNotAllowedError(item.path.name) from None
        if info.is_encrypted or info.uses_encryption:
            raise EncryptedInsertNotAllowedError(item.path.name)
        return self._indices(item, info.page_count)

    @staticmethod
    def _indices(item: InsertPdfSource, page_count: int) -> tuple[int, ...]:
        if item.pages is not None:
            return build_extract_plan_from_pages(item.pages, page_count).indices
        if item.range_text is not None:
            with range_errors_with_total(page_count):
                return build_extract_plan(item.range_text, page_count).indices
        return tuple(range(page_count))

    def _validate_image(self, item: InsertImageSource) -> tuple[int, ...]:
        path = item.path
        validate_windows_path(str(path), self._config.max_path_length)
        with controlled_errors():
            stat = self._files.stat_input(path)
            if not stat.exists:
                raise InputUnreadableError(path.name, InputProblem.NOT_FOUND)
            if not stat.is_regular_file:
                raise InputUnreadableError(path.name, InputProblem.NOT_A_FILE)
            if not stat.is_readable:
                raise InputUnreadableError(path.name, InputProblem.NO_PERMISSION)
            if stat.size_bytes > self._config.max_image_bytes:
                raise LimitExceededError(path.name, LIMIT_KIND_SIZE, self._config.max_image_bytes)
            self._converter.validate_images([path])
        return (0,)

    def _build_parts(
        self,
        resolved: Sequence[tuple[InsertSource, tuple[int, ...]]],
        stack: ExitStack,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> list[tuple[Path, Sequence[int]]]:
        """Partes en el orden exacto de ``items``; cada bloque contiguo de imágenes se convierte
        en un PDF temporal que se borra al salir de ``stack``."""
        parts: list[tuple[Path, Sequence[int]]] = []
        chunk: list[Path] = []

        def flush() -> None:
            if not chunk:
                return
            temp = stack.enter_context(self._files.make_scratch_temp(".pdf"))
            self._converter.images_to_pdf(list(chunk), temp.path, progress, token)
            parts.append((temp.path, tuple(range(len(chunk)))))
            chunk.clear()

        for item, indices in resolved:
            if isinstance(item, InsertImageSource):
                chunk.append(item.path)
                continue
            flush()
            parts.append((item.path, indices))
        flush()
        return parts
