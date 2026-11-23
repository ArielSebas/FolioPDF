"""Lista de imágenes PNG o JPG para crear un PDF: de 1 a 200 archivos."""
from __future__ import annotations

from typing import Final

from PySide6.QtWidgets import QWidget

from application.use_cases.images_to_pdf import MIN_IMAGES
from domain.config import AppConfig
from ui import strings_es
from ui.widgets.reorderable_file_list import ReorderableFileList

IMAGE_SUFFIXES: Final = frozenset({".png", ".jpg", ".jpeg"})
DEFAULT_MAX_IMAGES: Final = AppConfig().max_images


class ImageListWidget(ReorderableFileList):
    def __init__(self, max_images: int = DEFAULT_MAX_IMAGES, parent: QWidget | None = None) -> None:
        super().__init__(IMAGE_SUFFIXES, MIN_IMAGES, max_images, parent)
        self.setToolTip(strings_es.Lists.IMAGES_HINT)
