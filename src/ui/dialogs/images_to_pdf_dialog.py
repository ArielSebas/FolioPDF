"""Diálogo para elegir y ordenar las imágenes de un PDF nuevo (1 a 200 imágenes)."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from domain.errors import InvalidImageCountError
from ui import strings_es
from ui.widgets.image_list_widget import DEFAULT_MAX_IMAGES, ImageListWidget

ImagePicker = Callable[[], list[Path]]


class ImagesToPdfDialog(QDialog):
    """La lista se puede reordenar arrastrando; el orden de la lista es el orden del PDF."""

    def __init__(
        self,
        preselected: list[Path] | None = None,
        *,
        max_images: int = DEFAULT_MAX_IMAGES,
        pick_images: ImagePicker | None = None,
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.ImagesToPdfDialog
        self._max_images = max_images
        self._pick_images = pick_images if pick_images is not None else self._default_pick
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumSize(640, 460)

        self.list_widget = ImageListWidget(max_images)
        self.add_button = QPushButton(text.ADD)
        self.remove_button = QPushButton(text.REMOVE)
        self.remove_button.setToolTip(text.REMOVE_TOOLTIP)
        self.remove_all_button = QPushButton(text.REMOVE_ALL)
        self.remove_all_button.setToolTip(text.REMOVE_ALL_TOOLTIP)
        self.create_button = QPushButton(text.CREATE)
        self.create_button.setObjectName("primaryButton")
        self.cancel_button = QPushButton(strings_es.Dialogs.CANCEL)
        self.message_label = QLabel()
        self.message_label.setObjectName("errorText")
        self.message_label.setWordWrap(True)

        side = QHBoxLayout()
        side.addWidget(self.add_button)
        side.addWidget(self.remove_button)
        side.addWidget(self.remove_all_button)
        side.addStretch(1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(self.create_button)
        bottom.addWidget(self.cancel_button)
        layout = QVBoxLayout(self)
        hint = QLabel(strings_es.Lists.IMAGES_HINT)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(self.list_widget, 1)
        layout.addLayout(side)
        layout.addWidget(self.message_label)
        layout.addLayout(bottom)

        self.add_button.clicked.connect(self._on_add)
        self.remove_button.clicked.connect(self.list_widget.remove_selected)
        self.remove_all_button.clicked.connect(self.list_widget.clear_items)
        self.create_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        self.list_widget.order_changed.connect(self._refresh)
        self.list_widget.itemSelectionChanged.connect(self._refresh)
        self.list_widget.items_omitted.connect(self._on_omitted)
        if preselected:
            self.list_widget.add_paths(preselected)
        self._refresh()

    def images(self) -> list[Path]:
        """Imágenes en el orden elegido."""
        return self.list_widget.paths()

    def done(self, result: int) -> None:
        # Las miniaturas pendientes terminan antes de cerrar (el diálogo se destruye después).
        self.list_widget.wait_for_thumbnails()
        super().done(result)

    def accept(self) -> None:
        if not self.list_widget.has_enough():
            error = InvalidImageCountError(self.list_widget.count(), 1, self._max_images)
            self.message_label.setText(self._catalog.message_for(error))
            return
        super().accept()

    def _on_add(self) -> None:
        self.list_widget.add_paths(self._pick_images())

    def _on_omitted(self, count: int) -> None:
        del count
        self.message_label.setText(strings_es.Lists.LIMIT_REACHED.format(max=self._max_images))

    def _refresh(self) -> None:
        self.create_button.setEnabled(self.list_widget.has_enough())
        self.remove_button.setEnabled(bool(self.list_widget.selectedItems()))
        self.remove_all_button.setEnabled(self.list_widget.count() > 0)
        if self.list_widget.has_enough() and self.list_widget.count() < self._max_images:
            self.message_label.clear()

    def _default_pick(self) -> list[Path]:
        selected, _ = QFileDialog.getOpenFileNames(
            self,
            strings_es.ImagesToPdfDialog.PICK_TITLE,
            "",
            strings_es.ImagesToPdfDialog.PICK_FILTER,
        )
        return [Path(name) for name in selected]
