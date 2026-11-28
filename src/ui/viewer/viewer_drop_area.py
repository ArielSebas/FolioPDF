"""Contenedor del visor que acepta PDF arrastrados desde el Explorador para cambiar de documento.

Solo acepta el arrastre si trae al menos un ``.pdf`` y las soltadas están habilitadas (no hay una
operación en curso). Mientras se arrastra un PDF válido se dibuja un borde suave encima. La vista
no abre ni valida nada: emite ``pdfs_dropped`` con los PDF en el orden en que llegaron.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QResizeEvent
from PySide6.QtWidgets import QFrame, QWidget

from ui.welcome.welcome_view import classify_dropped


def _local_paths(event: QDragEnterEvent | QDragMoveEvent | QDropEvent) -> list[Path]:
    mime = event.mimeData()
    if not mime.hasUrls():
        return []
    return [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]


class ViewerDropArea(QWidget):
    pdfs_dropped = Signal(list)  # list[Path]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("viewerDropArea")
        self.setAcceptDrops(True)
        self._enabled = True
        self.overlay = QFrame(self)
        self.overlay.setObjectName("viewerDropOverlay")
        self.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.overlay.hide()

    @property
    def drops_enabled(self) -> bool:
        return self._enabled

    def set_drops_enabled(self, enabled: bool) -> None:
        """Con una operación en curso se rechazan las soltadas (y se quita el aviso visual)."""
        self._enabled = enabled
        if not enabled:
            self._show_overlay(False)

    def _accepts(self, paths: list[Path]) -> bool:
        return self._enabled and bool(classify_dropped(paths).pdfs)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._accepts(_local_paths(event)):
            event.acceptProposedAction()
            self._show_overlay(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._accepts(_local_paths(event)):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._show_overlay(False)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        self._show_overlay(False)
        pdfs = classify_dropped(_local_paths(event)).pdfs
        if not self._enabled or not pdfs:
            event.ignore()
            return
        event.acceptProposedAction()
        self.pdfs_dropped.emit(list(pdfs))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.overlay.setGeometry(self.rect())

    def _show_overlay(self, visible: bool) -> None:
        if visible:
            self.overlay.setGeometry(self.rect())
            self.overlay.raise_()
        self.overlay.setVisible(visible)
