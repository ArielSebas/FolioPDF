"""Miniaturas y documento lado a lado: cabecera «Páginas», divisor libre y pestañas laterales.

- La cabecera del panel izquierdo tiene dos botones: ocultar las miniaturas y alternar entre
  ver todas las páginas (oculta el documento) y volver a mostrar el documento.
- Si un panel queda colapsado (por botón o arrastrando el divisor hasta el borde), aparece en
  ese borde una pestaña vertical; un clic en cualquier punto de ella recupera el panel. Arriba,
  a la altura de la cabecera, la pestaña muestra un botón con el ícono del panel oculto y su
  flecha, para que se vea al instante dónde pulsar.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPaintEvent, QPen, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import strings_es
from ui.viewer.panel_splitter import PanelSplitter

EDGE_TAB_WIDTH: Final = 32
HEADER_BUTTON_SIZE: Final = 28
EDGE_BADGE_TOP: Final = 2  # misma altura que los botones de la cabecera «Páginas»
EDGE_BADGE_HEIGHT: Final = 44
_BADGE_BORDER: Final = QColor("#CBD5E1")
_BADGE_FILL: Final = QColor("#FFFFFF")
_BADGE_HOVER_BORDER: Final = QColor("#1D4ED8")
_BADGE_HOVER_FILL: Final = QColor("#E8EFFC")
_HEADER_ICON: Final = 16
_SCALE: Final = 3  # se dibuja a 3x: nítido también con escalado HiDPI
_COLORS: Final = (
    (QIcon.Mode.Normal, QColor("#475569")),
    (QIcon.Mode.Active, QColor("#1D4ED8")),
    (QIcon.Mode.Disabled, QColor("#A8B3C2")),
)

_Drawer = Callable[[QPainter, QColor], None]


def _pen(color: QColor, width: float = 1.6) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _icon(drawer: _Drawer, width: int, height: int) -> QIcon:
    icon = QIcon()
    for mode, color in _COLORS:
        pixmap = QPixmap(width * _SCALE, height * _SCALE)
        pixmap.setDevicePixelRatio(_SCALE)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        drawer(painter, color)
        painter.end()
        icon.addPixmap(pixmap, mode)
    return icon


def chevron_icon(pointing_left: bool) -> QIcon:
    """Flecha vectorial fina «‹» o «›» de 8×14 px."""

    def draw(painter: QPainter, color: QColor) -> None:
        painter.setPen(_pen(color, 2.0))
        tip, back = (1.5, 6.5) if pointing_left else (6.5, 1.5)
        path = QPainterPath(QPointF(back, 2))
        path.lineTo(tip, 7)
        path.lineTo(back, 12)
        painter.drawPath(path)

    return _icon(draw, 8, 14)


def _hide_panel_icon() -> QIcon:
    """Panel lateral con una flecha hacia la izquierda: ocultar las miniaturas."""

    def draw(painter: QPainter, color: QColor) -> None:
        painter.setPen(_pen(color))
        painter.drawRoundedRect(QRectF(1.5, 2.5, 13, 11), 1.5, 1.5)
        painter.drawLine(QPointF(6, 2.5), QPointF(6, 13.5))
        path = QPainterPath(QPointF(11.5, 5.5))
        path.lineTo(9, 8)
        path.lineTo(11.5, 10.5)
        painter.drawPath(path)

    return _icon(draw, _HEADER_ICON, _HEADER_ICON)


def show_pages_icon() -> QIcon:
    """Panel lateral con una flecha hacia la derecha: volver a mostrar las miniaturas."""

    def draw(painter: QPainter, color: QColor) -> None:
        painter.setPen(_pen(color))
        painter.drawRoundedRect(QRectF(1.5, 2.5, 13, 11), 1.5, 1.5)
        painter.drawLine(QPointF(6, 2.5), QPointF(6, 13.5))
        path = QPainterPath(QPointF(9, 5.5))
        path.lineTo(11.5, 8)
        path.lineTo(9, 10.5)
        painter.drawPath(path)

    return _icon(draw, _HEADER_ICON, _HEADER_ICON)


def _grid_icon() -> QIcon:
    """Cuadrícula de 2×2: ver todas las páginas."""

    def draw(painter: QPainter, color: QColor) -> None:
        painter.setPen(_pen(color))
        for x in (2.0, 9.0):
            for y in (2.0, 9.0):
                painter.drawRoundedRect(QRectF(x, y, 5, 5), 1, 1)

    return _icon(draw, _HEADER_ICON, _HEADER_ICON)


def document_icon() -> QIcon:
    """Hoja con líneas de texto: volver a mostrar el documento."""

    def draw(painter: QPainter, color: QColor) -> None:
        painter.setPen(_pen(color))
        body = QPainterPath(QPointF(3.5, 1.5))
        body.lineTo(9.5, 1.5)
        body.lineTo(12.5, 4.5)
        body.lineTo(12.5, 14.5)
        body.lineTo(3.5, 14.5)
        body.closeSubpath()
        painter.drawPath(body)
        for y in (7.0, 9.5, 12.0):
            painter.drawLine(QPointF(5.5, y), QPointF(10.5, y))

    return _icon(draw, _HEADER_ICON, _HEADER_ICON)


def _header_button(tooltip: str) -> QToolButton:
    button = QToolButton()
    button.setObjectName("pagesHeaderButton")
    button.setFixedSize(HEADER_BUTTON_SIZE, HEADER_BUTTON_SIZE)
    button.setIconSize(QSize(_HEADER_ICON, _HEADER_ICON))
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoRaise(True)
    _set_tip(button, tooltip)
    return button


def _set_tip(button: QToolButton, tooltip: str) -> None:
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)


class PagesHeader(QWidget):
    """Cabecera compacta del panel de miniaturas: título y dos botones a la derecha."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        text = strings_es.Viewer
        self.setObjectName("pagesHeader")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.title_label = QLabel(text.PAGES_PANEL_TITLE)
        self.title_label.setObjectName("pagesHeaderTitle")
        self.hide_button = _header_button(text.PANEL_HIDE_PAGES)
        self.hide_button.setIcon(_hide_panel_icon())
        self.view_button = _header_button(text.PANEL_SHOW_ALL_PAGES)
        self._grid_icon = _grid_icon()
        self._document_icon = document_icon()
        self.view_button.setIcon(self._grid_icon)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 2, 2)
        layout.setSpacing(2)
        layout.addWidget(self.title_label)
        layout.addStretch(1)
        layout.addWidget(self.view_button)
        layout.addWidget(self.hide_button)

    def set_document_hidden(self, hidden: bool) -> None:
        """En vista de cuadrícula completa, el botón pasa a «Mostrar documento»."""
        text = strings_es.Viewer
        self.view_button.setIcon(self._document_icon if hidden else self._grid_icon)
        _set_tip(self.view_button, text.PANEL_SHOW_DOCUMENT if hidden else text.PANEL_SHOW_ALL_PAGES)


class EdgeTab(QToolButton):
    """Pestaña vertical en el borde de un panel colapsado: toda su superficie es clicable.

    Además de la flecha centrada, dibuja arriba un botón con el ícono del panel oculto y su
    flecha, que se resalta al pasar el ratón (es la misma zona clicable, solo más visible).
    """

    def __init__(
        self,
        pointing_left: bool,
        tooltip: str,
        name: str,
        badge_icon: QIcon,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setText(strings_es.Ribbon.SYMBOL_PREVIOUS if pointing_left else strings_es.Ribbon.SYMBOL_NEXT)
        self._chevron = chevron_icon(pointing_left)
        self.badge_icon = badge_icon
        self.setIcon(self._chevron)
        self.setIconSize(QSize(8, 14))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(EDGE_TAB_WIDTH)
        self.setMinimumHeight(EDGE_BADGE_TOP + EDGE_BADGE_HEIGHT + 4)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        _set_tip(self, tooltip)

    def badge_rect(self) -> QRectF:
        """Zona del botón superior (dentro de la pestaña, a la altura de la cabecera)."""
        return QRectF(3.5, EDGE_BADGE_TOP + 0.5, self.width() - 7, EDGE_BADGE_HEIGHT - 1)

    def badge_highlighted(self) -> bool:
        return self.underMouse() or self.isDown()

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self.update()
        return super().event(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)  # fondo del QSS y flecha centrada
        hot = self.badge_highlighted()
        rect = self.badge_rect()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(_BADGE_HOVER_BORDER if hot else _BADGE_BORDER, 1))
        painter.setBrush(_BADGE_HOVER_FILL if hot else _BADGE_FILL)
        painter.drawRoundedRect(rect, 4, 4)
        mode = QIcon.Mode.Active if hot else QIcon.Mode.Normal
        center_x = round(rect.center().x())
        top = round(rect.top())
        icon_rect = QRect(center_x - _HEADER_ICON // 2, top + 5, _HEADER_ICON, _HEADER_ICON)
        painter.drawPixmap(icon_rect, self.badge_icon.pixmap(QSize(_HEADER_ICON, _HEADER_ICON), mode))
        chevron_rect = QRect(center_x - 3, top + 26, 6, 11)
        painter.drawPixmap(chevron_rect, self._chevron.pixmap(QSize(8, 14), mode))
        painter.end()

class SidePanels(QWidget):
    """Compone ``[pestaña izquierda] [miniaturas | documento] [pestaña derecha]``."""

    def __init__(
        self,
        pages: QWidget,
        document: QWidget,
        default_pages_width: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.Viewer
        self.header = PagesHeader()
        self.pages_column = QWidget()
        self.pages_column.setObjectName("pagesColumn")
        column = QVBoxLayout(self.pages_column)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.header)
        column.addWidget(pages, 1)

        self.splitter = PanelSplitter(default_pages_width)
        self.splitter.addWidget(self.pages_column)
        self.splitter.addWidget(document)
        self.splitter.setStretchFactor(1, 1)

        self.left_tab = EdgeTab(False, text.PANEL_SHOW_PAGES, "edgeTabLeft", show_pages_icon())
        self.right_tab = EdgeTab(True, text.PANEL_SHOW_DOCUMENT, "edgeTabRight", document_icon())
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.left_tab)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(self.right_tab)

        self.header.hide_button.clicked.connect(self.splitter.hide_pages)
        self.header.view_button.clicked.connect(self._toggle_document)
        self.left_tab.clicked.connect(self.splitter.restore)
        self.right_tab.clicked.connect(self.splitter.restore)
        self.splitter.state_changed.connect(self._apply_state)
        self._apply_state(self.splitter.state())

    def _toggle_document(self) -> None:
        if self.splitter.document_visible():
            self.splitter.hide_document()
        else:
            self.splitter.restore()

    def _apply_state(self, state: str) -> None:
        self.left_tab.setVisible(state == PanelSplitter.PAGES_HIDDEN)
        self.right_tab.setVisible(state == PanelSplitter.DOCUMENT_HIDDEN)
        self.header.set_document_hidden(state == PanelSplitter.DOCUMENT_HIDDEN)
