"""Exportar páginas de un PDF como imágenes PNG o JPG dentro de una carpeta nueva."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.image_converter import ImageConverterPort
from application.ports.pdf_engine import PdfEnginePort
from application.progress import ProgressCallback
from application.use_cases.common import (
    OperationResult,
    controlled_errors,
    range_errors_with_total,
    unique_folder_name,
)
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.images import (
    DEFAULT_JPG_QUALITY,
    ImageExportOptions,
    ImageFormat,
    ImageQuality,
    check_pixel_limit,
)
from domain.page_range import parse_page_ranges
from domain.paths import validate_windows_path

FOLDER_LABEL = "imágenes"


@dataclass(frozen=True)
class ImageExportRequest:
    """``output_parent`` es la carpeta donde se crea la carpeta nueva con las imágenes.

    ``range_text=None`` exporta todas las páginas. ``jpg_quality`` solo se valida con JPG.
    Siempre se crea una carpeta nueva, también para una sola imagen.
    """

    source: Path
    output_parent: Path
    range_text: str | None = None
    format: ImageFormat = ImageFormat.PNG
    quality: ImageQuality = ImageQuality.STANDARD_150
    jpg_quality: object = DEFAULT_JPG_QUALITY


class PdfToImages:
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
        self, request: ImageExportRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        info = self._validator.execute(request.source)
        with range_errors_with_total(info.page_count):
            indices = (
                list(range(info.page_count))
                if request.range_text is None
                else parse_page_ranges(request.range_text, info.page_count)
            )
        jpg_quality = (
            request.jpg_quality if request.format is ImageFormat.JPG else DEFAULT_JPG_QUALITY
        )
        options = ImageExportOptions(
            format=request.format,
            quality=request.quality,
            jpg_quality=jpg_quality,
            max_side_px=self._config.max_image_side_px,
        )
        folder_name = unique_folder_name(
            request.source.stem, FOLDER_LABEL, self._files.list_names(request.output_parent)
        )
        final_dir = request.output_parent / folder_name
        validate_windows_path(str(final_dir), self._config.max_path_length)
        size = self._files.stat_input(request.source).size_bytes
        with controlled_errors():
            with self._engine.open(request.source) as doc:
                for index in indices:  # el límite de píxeles se comprueba antes de escribir
                    width_pt, height_pt = self._engine.page_size_pt(doc, index)
                    check_pixel_limit(width_pt, height_pt, options.dpi, options.max_side_px)
                with self._files.begin_write_dir(final_dir, size) as pending:
                    paths = self._converter.pdf_to_images(
                        doc,
                        indices,
                        options,
                        pending.temp_path,
                        request.source.stem,
                        progress,
                        token,
                    )
                    names = [path.name for path in paths]
                    committed = pending.commit(token)
        return OperationResult(
            tuple(committed / name for name in names), tuple(1 for _ in names)
        )