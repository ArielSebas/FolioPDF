"""Tarjeta clicable de un archivo reciente: miniatura (o ícono PDF), nombre y carpeta."""
from __future__ import annotations

from pathlib import Path
from typing import Final

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QFontMetrics, QImage, QPixmap, QResizeEvent
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from ui.ribbon.icons import make_icon
from ui.styles.loader import is_theme_change
from ui.viewer.thumbnail_panel import fit_in_box

CARD_WIDTH: Final = 150
CARD_HEIGHT: Final = 156
THUMB_WIDTH: Final = 132
THUMB_HEIGHT: Final = 88
_ICON_SIZE: Final = 48


def folder_label(path: Path) -> str:
    """Nombre de la carpeta contenedora («Documentos»); en la raíz de una unidad, la unidad."""
    parent = path.parent
    return parent.name or str(parent)


def elide_two_lines(text: str, metrics: QFontMetrics, width: int) -> str:
    """``text`` en como máximo dos líneas de ``width`` píxeles; lo que sobra se elide en el
    medio de la segunda (así se conserva la extensión)."""
    if width <= 0 or metrics.horizontalAdvance(text) <= width:
        return text
    fit = len(text)
    while fit > 1 and metrics.horizontalAdvance(text[:fit]) > width:
        fit -= 1
    space = text.rfind(" ", 0, fit + 1)
    if space >= fit // 2:
        fit = space + 1  # corta en un espacio para no partir palabras
    first, rest = text[:fit].rstrip(), text[fit:]
    second = metrics.elidedText(rest, Qt.TextElideMode.ElideMiddle, width)
    return f"{first}\n{second}"


class ElidedLabel(QLabel):
    """Etiqueta que recorta su texto al ancho disponible con la fuente vigente."""

    def __init__(self, text: str, lines: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = text
        self._lines = lines
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._refresh()

    @property
    def full_text(self) -> str:
        return self._full_text

    def _refresh(self) -> None:
        width = max(self.width(), 0) or THUMB_WIDTH
        metrics = self.fontMetrics()
        if self._lines == 1:
            shown = metrics.elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, width)
        else:
            shown = elide_two_lines(self._full_text, metrics, width)
        if shown != self.text():
            self.setText(shown)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._refresh()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._refresh()


class RecentCard(QPushButton):
    """Un botón con tres partes. Las etiquetas no capturan el ratón: clic y resalte (hover)
    los recibe la tarjeta entera."""

    def __init__(self, path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = path
        self.setObjectName("recentCard")
        self.setFixedSize(CARD_WIDTH, CARD_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(str(path))
        self.setAccessibleName(path.name)
        self.has_thumbnail = False

        self.thumb_label = QLabel()
        self.thumb_label.setObjectName("recentCardThumb")
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setFixedSize(THUMB_WIDTH, THUMB_HEIGHT)
        self.thumb_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.name_label = ElidedLabel(path.name, 2)
        self.name_label.setObjectName("recentCardName")
        self.name_label.setFixedHeight(32)
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.folder_label = ElidedLabel(folder_label(path), 1)
        self.folder_label.setObjectName("recentCardFolder")
        self.folder_label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 6)
        layout.setSpacing(3)
        layout.addWidget(self.thumb_label, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.name_label)
        layout.addWidget(self.folder_label)
        self.show_pdf_icon()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event) and not self.has_thumbnail:
            self.show_pdf_icon()  # el icono sigue los colores del tema

    def show_pdf_icon(self) -> None:
        """Ícono vectorial de documento PDF (mientras carga o si no hay miniatura)."""
        self.has_thumbnail = False
        self.thumb_label.setPixmap(make_icon("pdf_document").pixmap(QSize(_ICON_SIZE, _ICON_SIZE)))

    def set_thumbnail(self, image: QImage | None) -> None:
        """Muestra la página 1; con ``None`` o una imagen vacía conserva el ícono PDF."""
        if image is None or image.isNull():
            return
        pixmap: QPixmap = fit_in_box(image, THUMB_WIDTH, THUMB_HEIGHT, Qt.AlignmentFlag.AlignVCenter)
        self.thumb_label.setPixmap(pixmap)
        self.has_thumbnail = True