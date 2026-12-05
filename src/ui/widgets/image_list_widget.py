"""Lista de imágenes PNG o JPG para crear un PDF (1 a 200), como tarjetas con miniatura real.

Las miniaturas se decodifican ya escaladas con ``QImageReader.setScaledSize`` en un hilo
secundario (``QImage`` es seguro fuera del hilo de la interfaz; ``QPixmap`` no). El hilo solo
deja el ``QImage`` en el ``UiDispatcher``: el ``QPixmap`` y el icono se crean en la interfaz.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Final

from PySide6.QtCore import QEvent, QSize, Qt, QThreadPool
from PySide6.QtGui import QColor, QIcon, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import QListWidgetItem, QWidget

from application.use_cases.images_to_pdf import MIN_IMAGES
from domain.config import AppConfig
from ui import strings_es
from ui.styles.loader import current_tokens, is_theme_change
from ui.widgets.reorderable_file_list import PATH_ROLE, CardStyle, ReorderableFileList
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

IMAGE_SUFFIXES: Final = frozenset({".png", ".jpg", ".jpeg"})
DEFAULT_MAX_IMAGES: Final = AppConfig().max_images
THUMBNAIL_SIZE: Final = QSize(112, 96)
IMAGE_CARD: Final = CardStyle(width=136, height=136, icon=THUMBNAIL_SIZE, wrapping=True)
_LOADED_ROLE: Final = Qt.ItemDataRole.UserRole + 1


def load_thumbnail(path: Path, size: QSize = THUMBNAIL_SIZE) -> QImage | None:
    """Decodifica la imagen directamente al tamaño de miniatura (sin cargarla entera).

    Respeta la orientación EXIF. Devuelve ``None`` si no se puede leer.
    """
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    original = reader.size()
    if original.isValid() and not original.isEmpty():
        # El escalado se aplica antes del giro EXIF: se calcula sobre el tamaño original.
        target = original.scaled(size, Qt.AspectRatioMode.KeepAspectRatio)
        if target.width() < original.width() or target.height() < original.height():
            reader.setScaledSize(target)
    image = reader.read()
    if image.isNull():
        return None
    if image.width() > size.width() or image.height() > size.height():
        image = image.scaled(
            size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    return image


class _Generation:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0

    @property
    def value(self) -> int:
        with self._lock:
            return self._value

    def bump(self) -> None:
        with self._lock:
            self._value += 1


def _placeholder_icon() -> QIcon:
    pixmap = QPixmap(THUMBNAIL_SIZE)
    pixmap.fill(QColor(current_tokens().surface_hover))
    return QIcon(pixmap)


class ImageListWidget(ReorderableFileList):
    def __init__(self, max_images: int = DEFAULT_MAX_IMAGES, parent: QWidget | None = None) -> None:
        super().__init__(IMAGE_SUFFIXES, MIN_IMAGES, max_images, parent, cards=IMAGE_CARD)
        self.setToolTip(strings_es.Lists.IMAGES_HINT)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._dispatcher = UiDispatcher(parent=self)
        self._generation = _Generation()
        self._placeholder = _placeholder_icon()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event):
            self._placeholder = _placeholder_icon()  # sigue los colores del tema
            for row in range(self.count()):
                if not self.item(row).data(_LOADED_ROLE):
                    self.item(row).setIcon(self._placeholder)

    def icon_for(self, path: Path) -> QIcon | None:
        return self._placeholder

    def on_item_added(self, item: QListWidgetItem, path: Path) -> None:
        generation = self._generation.value
        current = self._generation
        dispatcher = self._dispatcher

        def work() -> None:
            if current.value != generation:
                return
            image = load_thumbnail(path)
            dispatcher.post(lambda: self._apply_thumbnail(generation, str(path), image))

        dispatcher.begin()
        self._pool.start(DispatchedTask(work, dispatcher))

    def clear_items(self) -> None:
        self._generation.bump()
        super().clear_items()

    def wait_for_thumbnails(self, timeout_ms: int = 5000) -> bool:
        """Espera a que terminen las miniaturas pendientes y las aplica (pruebas y cierre)."""
        finished = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return finished

    def loaded_count(self) -> int:
        return sum(1 for row in range(self.count()) if self.item(row).data(_LOADED_ROLE))

    def _apply_thumbnail(self, generation: int, path: str, image: QImage | None) -> None:
        if generation != self._generation.value or image is None:
            return
        icon = QIcon(QPixmap.fromImage(image))
        for row in range(self.count()):
            item = self.item(row)
            if item.data(PATH_ROLE) == path and not item.data(_LOADED_ROLE):
                item.setIcon(icon)
                item.setData(_LOADED_ROLE, True)
