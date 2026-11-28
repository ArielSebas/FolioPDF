"""Divisor libre, cabecera «Páginas», pestañas laterales y doble clic en miniaturas."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QToolButton
from pytestqt.qtbot import QtBot

from tests.unit.ui.test_ux_improvements import _window_with_document
from ui import strings_es
from ui.main_window import MainWindow
from ui.ribbon.tab_home_view import HomeTab
from ui.viewer.panel_splitter import (
    GRIP_HEIGHT,
    GRIP_WIDTH,
    HANDLE_WIDTH,
    PanelSplitter,
    PanelSplitterHandle,
)
from ui.viewer.side_panels import (
    EDGE_BADGE_HEIGHT,
    EDGE_BADGE_TOP,
    EDGE_TAB_WIDTH,
    HEADER_BUTTON_SIZE,
    SidePanels,
)

DEFAULT_WIDTH = 170


def _setup(qtbot: QtBot, tmp_path: Path) -> tuple[MainWindow, PanelSplitter, SidePanels]:
    window = _window_with_document(qtbot, tmp_path)
    splitter = window.splitter
    splitter.setSizes([200, 800])
    splitter.splitterMoved.emit(200, 1)  # como si la persona hubiera arrastrado hasta 200 px
    return window, splitter, window.side_panels


def _tabs(panels: SidePanels) -> tuple[bool, bool]:
    return panels.left_tab.isVisibleTo(panels), panels.right_tab.isVisibleTo(panels)


def _drag_to(qtbot: QtBot, splitter: PanelSplitter, sizes: list[int], pos: int) -> None:
    splitter.setSizes(sizes)
    splitter.splitterMoved.emit(pos, 1)  # lo que emite Qt al soltar el divisor en un borde


# -- divisor libre ----------------------------------------------------------------------------


def test_ribbon_has_no_thumbnails_button(qtbot: QtBot) -> None:
    tab = HomeTab()
    qtbot.addWidget(tab)
    assert not hasattr(tab, "thumbnails_button")
    assert not any(tool.label == "Miniaturas" for tool in strings_es.Ribbon.TOOLS)


def test_handle_is_free_to_drag_without_embedded_buttons(qtbot: QtBot, tmp_path: Path) -> None:
    _window, splitter, _panels = _setup(qtbot, tmp_path)
    handle = splitter.handle(1)
    assert isinstance(handle, PanelSplitterHandle)
    assert handle.findChildren(QToolButton) == []
    assert splitter.opaqueResize()
    assert splitter.handleWidth() == HANDLE_WIDTH == 14
    assert handle.cursor().shape() == Qt.CursorShape.SplitHCursor
    assert splitter.childrenCollapsible()


def test_handle_highlights_its_grip_on_hover(qtbot: QtBot, tmp_path: Path) -> None:
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QHoverEvent
    from PySide6.QtWidgets import QApplication

    _window, splitter, _panels = _setup(qtbot, tmp_path)
    handle = splitter.handle(1)
    assert isinstance(handle, PanelSplitterHandle) and not handle.hovered
    point = QPointF(5, 5)
    QApplication.sendEvent(handle, QHoverEvent(QEvent.Type.HoverEnter, point, point, QPointF(-1, -1)))
    assert handle.hovered
    QApplication.sendEvent(handle, QHoverEvent(QEvent.Type.HoverLeave, point, point, point))
    assert not handle.hovered
    assert not handle.grab().isNull()  # el indicador se dibuja sin errores


def test_dragging_remembers_the_last_useful_width(qtbot: QtBot, tmp_path: Path) -> None:
    _window, splitter, panels = _setup(qtbot, tmp_path)
    _drag_to(qtbot, splitter, [260, 740], 260)
    assert splitter.pages_width == 260
    panels.header.hide_button.click()
    panels.left_tab.click()
    assert splitter.sizes()[0] == 260


# -- cabecera «Páginas» -----------------------------------------------------------------------


def test_header_shows_title_and_two_comfortable_buttons(qtbot: QtBot, tmp_path: Path) -> None:
    _window, _splitter, panels = _setup(qtbot, tmp_path)
    header = panels.header
    assert header.isVisibleTo(panels)
    assert header.pages_tab.text() == "Páginas" and header.toc_tab.text() == "Índice"
    for button in (header.hide_button, header.view_button):
        assert button.size().width() == HEADER_BUTTON_SIZE == button.size().height()
        assert not button.icon().isNull()
    assert header.hide_button.toolTip() == "Ocultar panel de páginas"
    assert header.view_button.toolTip() == strings_es.Viewer.PANEL_SHOW_ALL_PAGES


def test_header_hide_button_collapses_the_thumbnails(qtbot: QtBot, tmp_path: Path) -> None:
    _window, splitter, panels = _setup(qtbot, tmp_path)
    panels.header.hide_button.click()
    assert splitter.state() == PanelSplitter.PAGES_HIDDEN
    assert splitter.sizes()[0] == 0
    assert splitter.pages_width == 200
    assert _tabs(panels) == (True, False)


def test_header_view_button_toggles_grid_view_and_document(qtbot: QtBot, tmp_path: Path) -> None:
    _window, splitter, panels = _setup(qtbot, tmp_path)
    view = panels.header.view_button
    grid_icon = view.icon().cacheKey()
    view.click()
    assert splitter.state() == PanelSplitter.DOCUMENT_HIDDEN and splitter.sizes()[1] == 0
    assert view.toolTip() == "Mostrar documento"
    assert view.icon().cacheKey() != grid_icon  # cambia el ícono
    assert _tabs(panels) == (False, True)
    view.click()
    assert splitter.state() == PanelSplitter.BOTH and splitter.sizes()[0] == 200
    assert view.toolTip() == strings_es.Viewer.PANEL_SHOW_ALL_PAGES
    assert view.icon().cacheKey() == grid_icon


# -- pestañas laterales -----------------------------------------------------------------------


def test_both_panels_visible_hide_both_edge_tabs(qtbot: QtBot, tmp_path: Path) -> None:
    _window, splitter, panels = _setup(qtbot, tmp_path)
    assert splitter.state() == PanelSplitter.BOTH
    assert _tabs(panels) == (False, False)


@pytest.mark.parametrize("by_drag", [False, True], ids=["boton", "arrastre"])
def test_left_tab_appears_when_pages_collapse_and_any_point_restores(
    qtbot: QtBot, tmp_path: Path, by_drag: bool
) -> None:
    _window, splitter, panels = _setup(qtbot, tmp_path)
    if by_drag:
        _drag_to(qtbot, splitter, [0, 1000], 0)
    else:
        panels.header.hide_button.click()
    tab = panels.left_tab
    assert _tabs(panels) == (True, False)
    assert tab.width() == EDGE_TAB_WIDTH and tab.height() > 100  # franja alta, fácil de pulsar
    assert tab.toolTip() == "Mostrar panel de páginas" and tab.text() == "›"
    assert tab.geometry().left() == 0  # pegada al borde izquierdo
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton, pos=QPoint(4, 6))  # lejos de la flecha
    assert splitter.state() == PanelSplitter.BOTH
    assert splitter.sizes()[0] == 200
    assert _tabs(panels) == (False, False)


@pytest.mark.parametrize("by_drag", [False, True], ids=["boton", "arrastre"])
def test_right_tab_appears_when_document_collapses_and_any_point_restores(
    qtbot: QtBot, tmp_path: Path, by_drag: bool
) -> None:
    _window, splitter, panels = _setup(qtbot, tmp_path)
    if by_drag:
        _drag_to(qtbot, splitter, [1000, 0], 1000)
    else:
        panels.header.view_button.click()
    tab = panels.right_tab
    assert _tabs(panels) == (False, True)
    assert tab.width() == EDGE_TAB_WIDTH and tab.height() > 100
    assert tab.toolTip() == "Mostrar documento" and tab.text() == "‹"
    assert tab.geometry().right() == panels.width() - 1  # pegada al borde derecho
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton, pos=QPoint(EDGE_TAB_WIDTH - 4, tab.height() - 6))
    assert splitter.state() == PanelSplitter.BOTH
    assert splitter.sizes()[0] == 200
    assert _tabs(panels) == (False, False)


# -- doble clic en miniaturas -----------------------------------------------------------------


def _double_click_page(qtbot: QtBot, window: MainWindow, row: int) -> None:
    panel = window.thumbnails
    assert panel is not None
    qtbot.wait(50)  # la cuadrícula se recoloca en diferido tras cambiar el ancho del panel
    rect = panel.visualItemRect(panel.item(row))
    assert panel.itemAt(rect.center()) is panel.item(row)
    center = rect.center()
    qtbot.mouseDClick(panel.viewport(), Qt.MouseButton.LeftButton, pos=center)


def test_double_click_in_grid_view_restores_document_and_navigates(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, splitter, panels = _setup(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    panels.header.view_button.click()
    assert not splitter.document_visible()
    _double_click_page(qtbot, window, 2)
    assert splitter.state() == PanelSplitter.BOTH
    assert _tabs(panels) == (False, False)
    qtbot.waitUntil(lambda: viewer.current_page == 3, timeout=5000)


def test_double_click_with_both_panels_only_navigates(qtbot: QtBot, tmp_path: Path) -> None:
    window, splitter, _panels = _setup(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    before = splitter.sizes()
    _double_click_page(qtbot, window, 3)
    assert splitter.sizes() == before
    qtbot.waitUntil(lambda: viewer.current_page == 4, timeout=5000)


# -- PDF nuevo y textos -----------------------------------------------------------------------


@pytest.mark.parametrize("collapse", ["pages", "document"])
def test_a_new_pdf_restores_both_panels_and_hides_both_tabs(
    qtbot: QtBot, tmp_path: Path, collapse: str
) -> None:
    window, splitter, panels = _setup(qtbot, tmp_path)
    if collapse == "pages":
        panels.header.hide_button.click()
    else:
        panels.header.view_button.click()
    window.set_document_open(None)
    assert window.open_pdf(tmp_path / "otro.pdf")
    assert splitter.state() == PanelSplitter.BOTH
    assert splitter.sizes()[0] == DEFAULT_WIDTH
    assert _tabs(panels) == (False, False)
    assert panels.header.view_button.toolTip() == strings_es.Viewer.PANEL_SHOW_ALL_PAGES


def test_every_new_tooltip_fits_the_limit() -> None:
    text = strings_es.Viewer
    for tip in (
        text.PANEL_HIDE_PAGES,
        text.PANEL_SHOW_ALL_PAGES,
        text.PANEL_SHOW_PAGES,
        text.PANEL_SHOW_DOCUMENT,
    ):
        assert 0 < len(tip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert text.PANEL_SHOW_PAGES == "Mostrar panel de páginas"
    assert text.PANEL_SHOW_DOCUMENT == "Mostrar documento"


def test_stylesheet_styles_header_and_edge_tabs_with_hover() -> None:
    from ui.styles.loader import read_stylesheet

    sheet = read_stylesheet()
    for selector in (
        "QSplitter#viewerSplitter::handle:horizontal:hover",
        "QToolButton#pagesHeaderButton:hover",
        "QToolButton#edgeTabLeft:hover",
        "QWidget#pagesHeader",
    ):
        assert selector in sheet
    assert "splitterArrow" not in sheet  # los botones del divisor ya no existen


# -- micro-ajustes visuales -------------------------------------------------------------------


def _handle(splitter: PanelSplitter) -> PanelSplitterHandle:
    handle = splitter.handle(1)
    assert isinstance(handle, PanelSplitterHandle)
    return handle


def test_grip_is_a_centered_vertical_pill(qtbot: QtBot, tmp_path: Path) -> None:
    _window, splitter, _panels = _setup(qtbot, tmp_path)
    handle = _handle(splitter)
    rect = handle.grip_rect()
    assert (rect.width(), rect.height()) == (GRIP_WIDTH, GRIP_HEIGHT) == (4.0, 36.0)
    assert abs(rect.center().x() - handle.width() / 2) < 0.01
    assert abs(rect.center().y() - handle.height() / 2) < 0.01


def test_grip_turns_highlighted_while_dragging(qtbot: QtBot, tmp_path: Path) -> None:
    _window, splitter, _panels = _setup(qtbot, tmp_path)
    handle = _handle(splitter)
    assert not handle.highlighted
    middle = QPoint(handle.width() // 2, handle.height() // 2)
    qtbot.mousePress(handle, Qt.MouseButton.LeftButton, pos=middle)
    assert handle.highlighted
    qtbot.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=middle)
    assert not handle.highlighted


@pytest.mark.parametrize("collapse", ["pages", "document"])
def test_grip_is_not_drawn_next_to_a_collapsed_panel(
    qtbot: QtBot, tmp_path: Path, collapse: str
) -> None:
    _window, splitter, panels = _setup(qtbot, tmp_path)
    handle = _handle(splitter)
    assert handle.grip_visible()
    if collapse == "pages":
        panels.header.hide_button.click()
    else:
        panels.header.view_button.click()
    assert not handle.grip_visible()
    image = handle.grab().toImage()
    center = image.pixelColor(image.width() // 2, image.height() // 2)
    edge = image.pixelColor(0, image.height() // 2)
    assert center == edge  # fondo liso: sin píldora ni bordes que dupliquen la pestaña
    panels.left_tab.click() if collapse == "pages" else panels.right_tab.click()
    assert handle.grip_visible()


def test_edge_tabs_show_a_visible_reopen_button_at_the_top(qtbot: QtBot, tmp_path: Path) -> None:
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QHoverEvent
    from PySide6.QtWidgets import QApplication

    _window, _splitter, panels = _setup(qtbot, tmp_path)
    panels.header.hide_button.click()
    tab = panels.left_tab
    assert tab.width() == EDGE_TAB_WIDTH == 32
    assert not tab.badge_icon.isNull()
    badge = tab.badge_rect()
    assert badge.top() <= EDGE_BADGE_TOP + 1 and badge.height() >= EDGE_BADGE_HEIGHT - 1
    assert badge.bottom() < panels.header.height() + EDGE_BADGE_HEIGHT  # arriba, junto a la cabecera
    normal = tab.grab().toImage().pixelColor(round(badge.center().x()), round(badge.top()) + 2)
    point = QPointF(10, 10)
    QApplication.sendEvent(tab, QHoverEvent(QEvent.Type.HoverEnter, point, point, QPointF(-1, -1)))
    tab.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    hovered = tab.grab().toImage().pixelColor(round(badge.center().x()), round(badge.top()) + 2)
    assert tab.badge_highlighted() and hovered != normal  # aspecto de botón al pasar el ratón
    tab.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton, pos=badge.center().toPoint())
    assert panels.splitter.state() == PanelSplitter.BOTH
    panels.header.view_button.click()
    assert not panels.right_tab.badge_icon.isNull()
    assert panels.right_tab.width() == EDGE_TAB_WIDTH
