"""Divisor libre entre miniaturas (izquierda) y documento (derecha).

Toda la barra sirve para arrastrar (``opaqueResize``): no lleva botones dentro. Una píldora
vertical marca dónde agarrar: gris en reposo y azul al pasar el ratón o arrastrar. Con un panel
colapsado no se dibuja (ni la píldora ni los bordes), para no duplicar la pestaña lateral. El divisor recuerda el último
ancho útil del panel de miniaturas (al arrastrar y antes de colapsar) y avisa con
``state_changed`` cada vez que cambia el reparto, para que ``SidePanels`` muestre u oculte las
pestañas laterales.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QResizeEvent
from PySide6.QtWidgets import QSplitter, QSplitterHandle, QWidget

HANDLE_WIDTH: Final = 14
GRIP_WIDTH: Final = 4.0
GRIP_HEIGHT: Final = 36.0
_FALLBACK_TOTAL: Final = 1000
_GRIP_COLOR: Final = QColor("#B6C2D2")
_GRIP_HOVER_COLOR: Final = QColor("#1D4ED8")
_COLLAPSED_BACKGROUND: Final = QColor("#F1F5F9")  # igual que la pestaña lateral


class PanelSplitterHandle(QSplitterHandle):
    """Barra de arrastre con una píldora vertical de agarre centrada."""

    def __init__(self, orientation: Qt.Orientation, parent: QSplitter) -> None:
        super().__init__(orientation, parent)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._hovered = False
        self._dragging = False

    @property
    def hovered(self) -> bool:
        return self._hovered

    @property
    def highlighted(self) -> bool:
        """La píldora va en azul: ratón encima o arrastrando."""
        return self._hovered or self._dragging

    def grip_visible(self) -> bool:
        """Sin panel colapsado; si no, la pestaña lateral ya marca el borde."""
        splitter = self.splitter()
        return not isinstance(splitter, PanelSplitter) or splitter.state() == PanelSplitter.BOTH

    def grip_rect(self) -> QRectF:
        return QRectF(
            (self.width() - GRIP_WIDTH) / 2,
            (self.height() - GRIP_HEIGHT) / 2,
            GRIP_WIDTH,
            GRIP_HEIGHT,
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        if self._dragging:
            self._dragging = False
            self.update()

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self._hovered = event.type() == QEvent.Type.HoverEnter
            self.update()
        return super().event(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        if not self.grip_visible():
            # Panel colapsado: fondo liso del color de la pestaña, sin bordes ni píldora.
            painter = QPainter(self)
            painter.fillRect(self.rect(), _COLLAPSED_BACKGROUND)
            painter.end()
            return
        super().paintEvent(event)  # fondo y bordes del QSS
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_GRIP_HOVER_COLOR if self.highlighted else _GRIP_COLOR)
        painter.drawRoundedRect(self.grip_rect(), GRIP_WIDTH / 2, GRIP_WIDTH / 2)
        painter.end()


class PanelSplitter(QSplitter):
    """Dos paneles (miniaturas y documento) con un divisor libre y memoria del ancho útil."""

    BOTH: Final = "both"
    PAGES_HIDDEN: Final = "pages_hidden"
    DOCUMENT_HIDDEN: Final = "document_hidden"

    state_changed = Signal(str)  # BOTH, PAGES_HIDDEN o DOCUMENT_HIDDEN

    def __init__(self, default_pages_width: int, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._default_pages_width = default_pages_width
        self._pages_width = default_pages_width  # último ancho útil (> 0) de las miniaturas
        self.setObjectName("viewerSplitter")
        self.setOpaqueResize(True)  # las miniaturas se recolocan en vivo al arrastrar
        self.setHandleWidth(HANDLE_WIDTH)
        self.setChildrenCollapsible(True)  # arrastrar hasta el borde colapsa el panel
        self.splitterMoved.connect(self._on_moved)

    def createHandle(self) -> QSplitterHandle:
        return PanelSplitterHandle(self.orientation(), self)

    # -- estado -----------------------------------------------------------------------------

    def state(self) -> str:
        sizes = self.sizes()
        if len(sizes) < 2 or sum(sizes) == 0:
            return self.BOTH  # aún sin reparto (ventana sin mostrar)
        if sizes[0] == 0:
            return self.PAGES_HIDDEN
        if sizes[1] == 0:
            return self.DOCUMENT_HIDDEN
        return self.BOTH

    def pages_visible(self) -> bool:
        return self.state() != self.PAGES_HIDDEN

    def document_visible(self) -> bool:
        return self.state() != self.DOCUMENT_HIDDEN

    @property
    def pages_width(self) -> int:
        """Último ancho útil (> 0) del panel de miniaturas."""
        return self._pages_width

    def _total(self) -> int:
        return sum(self.sizes()) or self.width() or _FALLBACK_TOTAL

    # -- acciones ---------------------------------------------------------------------------

    def hide_pages(self) -> None:
        """Oculta las miniaturas guardando su ancho para poder recuperarlas."""
        self._remember_width()
        self.setSizes([0, self._total()])
        self._notify()

    def hide_document(self) -> None:
        """Oculta el documento: las miniaturas ocupan todo el ancho (vista de cuadrícula)."""
        self._remember_width()
        self.setSizes([self._total(), 0])
        self._notify()

    def restore(self) -> None:
        """Vuelve a mostrar ambos paneles con el último ancho útil de las miniaturas."""
        self._apply_pages_width(self._pages_width)

    def set_pages_width(self, width: int) -> None:
        """Fija el ancho del panel izquierdo; con un panel colapsado solo lo recuerda."""
        self._pages_width = max(1, width)
        if self.state() == self.BOTH:
            self._apply_pages_width(self._pages_width)

    def reset(self) -> None:
        """Proporción normal (p. ej. al abrir otro PDF)."""
        self._pages_width = self._default_pages_width
        self._apply_pages_width(self._pages_width)

    def _apply_pages_width(self, width: int) -> None:
        total = self._total()
        width = max(1, min(width, total - 1))
        self.setSizes([width, total - width])
        self._notify()

    def _remember_width(self) -> None:
        sizes = self.sizes()
        if len(sizes) >= 2 and sizes[0] > 0 and sizes[1] > 0:
            self._pages_width = sizes[0]

    def _on_moved(self, _pos: int, _index: int) -> None:
        self._remember_width()
        self._notify()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._notify()

    def _notify(self) -> None:
        if self.count() > 1:
            self.handle(1).update()  # la píldora aparece o desaparece según el estado
        self.state_changed.emit(self.state())
