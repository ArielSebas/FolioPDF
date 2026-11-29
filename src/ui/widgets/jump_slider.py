"""Deslizador que salta al punto donde se hace clic y permite seguir arrastrando desde ahí."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QSlider, QStyle, QStyleOptionSlider, QWidget


class JumpSlider(QSlider):
    """Un clic izquierdo en cualquier punto del riel pone la perilla en ese valor exacto (en vez
    de moverla de a ``pageStep``) y deja el deslizador «pulsado»: mientras el botón sigue
    abajo, mover el ratón arrastra la perilla y no se avisa de un soltado hasta el final.
    Al soltar se emite ``sliderReleased`` como en un arrastre normal. Teclado y rueda
    funcionan igual que en ``QSlider``.
    """

    def __init__(
        self, orientation: Qt.Orientation = Qt.Orientation.Horizontal, parent: QWidget | None = None
    ) -> None:
        super().__init__(orientation, parent)

    def value_at(self, position: float) -> int:
        """Valor correspondiente a una coordenada del ratón (la perilla queda centrada en ella)."""
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        style = self.style()
        groove = style.subControlRect(
            QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderGroove, self
        )
        handle = style.subControlRect(
            QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, self
        )
        if self.orientation() == Qt.Orientation.Horizontal:
            span = groove.width() - handle.width()
            offset = position - groove.x() - handle.width() / 2
        else:
            span = groove.height() - handle.height()
            offset = position - groove.y() - handle.height() / 2
        return int(
            QStyle.sliderValueFromPosition(
                self.minimum(),
                self.maximum(),
                round(offset),
                max(span, 1),
                option.upsideDown,
            )
        )

    def _coordinate(self, event: QMouseEvent) -> float:
        point = event.position()
        return point.x() if self.orientation() == Qt.Orientation.Horizontal else point.y()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.setSliderDown(True)  # antes del salto: nadie calcula mientras se mantiene pulsado
        self.setValue(self.value_at(self._coordinate(event)))
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.isSliderDown() and event.buttons() & Qt.MouseButton.LeftButton:
            self.setValue(self.value_at(self._coordinate(event)))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.setSliderDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)
