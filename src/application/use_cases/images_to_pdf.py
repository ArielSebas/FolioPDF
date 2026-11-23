"""Crear un único PDF a partir de una lista ordenada de imágenes."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.image_converter import ImageConverterPort
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult, check_destination, controlled_errors
from domain.config import AppConfig
from domain.errors import InputUnreadableError, InvalidImageCountError, LimitExceededError
from domain.file_policy import LIMIT_KIND_SIZE, InputProblem
from domain.paths import validate_windows_path

MIN_IMAGES = 1


@dataclass(frozen=True)
class ImagesToPdfRequest:
    images: Sequence[Path]
    destination: Path
    overwrite: bool = False


class ImagesToPdf:
    def __init__(
        self,
        converter: ImageConverterPort,
        files: FileStorePort,
        config: AppConfig,
    ) -> None:
        self._converter = converter
        self._files = files
        self._config = config

    def execute(
        self, request: ImagesToPdfRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        images = list(request.images)
        maximum = self._config.max_images
        if not MIN_IMAGES <= len(images) <= maximum:
            raise InvalidImageCountError(len(images), MIN_IMAGES, maximum)
        with controlled_errors():
            total_bytes = self._validate_all(images)
        check_destination(
            self._files,
            request.destination,
            images,
            self._config.max_path_length,
            overwrite=request.overwrite,
        )
        with controlled_errors():
            with self._files.begin_write(request.destination, total_bytes) as pending:
                self._converter.images_to_pdf(images, pending.temp_path, progress, token)
                final = pending.commit(token)
        return OperationResult((final,), (len(images),))

    def _validate_all(self, images: Sequence[Path]) -> int:
        """Valida todas en orden antes de escribir; el primer problema detiene la validación."""
        total = 0
        for path in images:
            validate_windows_path(str(path), self._config.max_path_length)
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
            total += stat.size_bytes
        return total