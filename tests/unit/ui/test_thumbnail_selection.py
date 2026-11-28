"""Selección múltiple de miniaturas (clic, Ctrl y Mayús) sincronizada con el campo «Páginas:»."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QListView
from pytestqt.qtbot import QtBot

from tests.unit.ui.test_ux_improvements import PAGES, _window_with_document
from ui import strings_es
from ui.main_window import MainWindow
from ui.viewer.thumbnail_panel import GRID_HEIGHT, GRID_WIDTH, ThumbnailPanel

NO_MODIFIER = Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier


def _setup(qtbot: QtBot, tmp_path: Path) -> tuple[MainWindow, ThumbnailPanel]:
    window = _window_with_document(qtbot, tmp_path)
    panel = window.thumbnails
    assert panel is not None and panel.count() == PAGES
    window.ribbon.setCurrentWidget(window.organize_tab)
    return window, panel


def _click(qtbot: QtBot, panel: ThumbnailPanel, row: int, modifier: Qt.KeyboardModifier) -> None:
    center = panel.visualItemRect(panel.item(row)).center()
    qtbot.mouseClick(panel.viewport(), Qt.MouseButton.LeftButton, modifier, center)


def test_plain_click_still_navigates_and_does_not_touch_the_field(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, panel = _setup(qtbot, tmp_path)
    requested: list[int] = []
    panel.page_requested.connect(requested.append)
    window.organize_tab.range_edit.setText("2")
    _click(qtbot, panel, 2, NO_MODIFIER)
    assert requested and requested[-1] == 3
    assert window.organize_tab.range_text() == "2"


def test_ctrl_and_shift_clicks_select_pages_without_navigating(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    _click(qtbot, panel, 0, NO_MODIFIER)
    requested: list[int] = []
    panel.page_requested.connect(requested.append)
    _click(qtbot, panel, 2, CTRL)
    assert panel.selected_rows() == [0, 2]
    assert window.organize_tab.range_text() == "1, 3"
    _click(qtbot, panel, 3, SHIFT)
    assert panel.selected_rows() == [2, 3] or panel.selected_rows() == [0, 2, 3]
    assert requested == []  # Ctrl y Mayús no mueven el visor


def test_selection_is_written_in_compact_form(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    _click(qtbot, panel, 0, NO_MODIFIER)
    _click(qtbot, panel, 2, SHIFT)
    assert window.organize_tab.range_text() == "1-3"
    _click(qtbot, panel, 1, CTRL)  # quita la página 2
    assert window.organize_tab.range_text() == "1, 3"


def test_scrolling_the_viewer_keeps_a_multiple_selection(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    _click(qtbot, panel, 0, NO_MODIFIER)
    _click(qtbot, panel, 1, SHIFT)
    panel.set_current_page(4)
    assert panel.selected_rows() == [0, 1]
    assert window.organize_tab.range_text() == "1-2"


def test_typing_in_the_field_updates_the_thumbnails_without_a_signal_loop(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, panel = _setup(qtbot, tmp_path)
    organize = window.organize_tab
    emitted: list[list[int]] = []
    panel.selection_edited.connect(emitted.append)
    typed: list[str] = []
    organize.range_typed.connect(typed.append)

    qtbot.keyClicks(organize.range_edit, "1-2, 4")
    assert panel.selected_rows() == [0, 1, 3]
    assert organize.range_text() == "1-2, 4"  # el texto escrito no se reformatea
    assert emitted == []  # las miniaturas no devuelven nada al campo
    assert typed[-1] == "1-2, 4"


def test_incomplete_or_invalid_text_keeps_the_selection_and_empty_text_clears_it(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, panel = _setup(qtbot, tmp_path)
    organize = window.organize_tab
    organize.range_edit.setFocus()
    qtbot.keyClicks(organize.range_edit, "2-3")
    assert panel.selected_rows() == [1, 2]
    qtbot.keyClicks(organize.range_edit, ",")  # incompleto: no toca las miniaturas
    assert panel.selected_rows() == [1, 2]
    qtbot.keyClicks(organize.range_edit, "99")  # fuera de rango
    assert panel.selected_rows() == [1, 2]
    qtbot.keyClick(organize.range_edit, Qt.Key.Key_A, CTRL)
    qtbot.keyClick(organize.range_edit, Qt.Key.Key_Backspace)
    assert panel.selected_rows() == [panel.currentRow()]  # vuelve al resalte de la página actual


def test_programmatic_changes_do_not_emit_selection_signals(qtbot: QtBot, tmp_path: Path) -> None:
    _window, panel = _setup(qtbot, tmp_path)
    emitted: list[list[int]] = []
    panel.selection_edited.connect(emitted.append)
    panel.set_selected_pages([0, 1])
    panel.set_current_page(3)
    panel.set_selected_pages([])
    assert emitted == []


def test_changing_document_resets_the_selection_mode(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    _click(qtbot, panel, 0, NO_MODIFIER)
    _click(qtbot, panel, 1, CTRL)
    window.set_document_open(None)
    assert window.organize_tab.range_text() == ""
    assert panel.count() == 0


def _mouse(
    panel: ThumbnailPanel, kind: QEvent.Type, pos: QPoint, button: Qt.MouseButton, buttons: Qt.MouseButton
) -> None:
    viewport = panel.viewport()
    event = QMouseEvent(kind, QPointF(pos), QPointF(viewport.mapToGlobal(pos)), button, buttons, NO_MODIFIER)
    QApplication.sendEvent(viewport, event)


def _drag(panel: ThumbnailPanel, start: QPoint, end: QPoint) -> None:
    left = Qt.MouseButton.LeftButton
    _mouse(panel, QEvent.Type.MouseButtonPress, start, left, left)
    middle = QPoint((start.x() + end.x()) // 2, (start.y() + end.y()) // 2)
    for point in (middle, end):
        _mouse(panel, QEvent.Type.MouseMove, point, Qt.MouseButton.NoButton, left)
    _mouse(panel, QEvent.Type.MouseButtonRelease, end, left, Qt.MouseButton.NoButton)


def test_dragging_over_several_thumbnails_fills_the_pages_field(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    window.organize_tab.range_edit.setText("4")
    requested: list[int] = []
    panel.page_requested.connect(requested.append)
    first = panel.visualItemRect(panel.item(0)).center()
    third = panel.visualItemRect(panel.item(2)).center()
    _drag(panel, first, third)
    assert panel.selected_rows() == [0, 1, 2]
    assert window.organize_tab.range_text() == "1-3"
    assert requested[-1:] in ([], [1])  # solo el clic inicial pudo navegar; arrastrar no


def test_drag_selection_survives_viewer_scrolling_and_does_not_loop(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    typed: list[str] = []
    window.organize_tab.range_typed.connect(typed.append)
    _drag(panel, panel.visualItemRect(panel.item(0)).center(), panel.visualItemRect(panel.item(1)).center())
    panel.set_current_page(4)
    assert panel.selected_rows() == [0, 1]
    assert window.organize_tab.range_text() == "1-2"
    assert typed == []  # rellenar el campo desde el panel nunca cuenta como escritura


def test_simple_click_after_a_drag_navigates_and_keeps_the_written_range(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, panel = _setup(qtbot, tmp_path)
    _drag(panel, panel.visualItemRect(panel.item(0)).center(), panel.visualItemRect(panel.item(1)).center())
    requested: list[int] = []
    panel.page_requested.connect(requested.append)
    _click(qtbot, panel, 3, NO_MODIFIER)
    assert requested and requested[-1] == 4
    assert window.organize_tab.range_text() == "1-2"


def test_thumbnail_grid_is_adaptive_and_uses_fixed_cells(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    assert panel.viewMode() is QListView.ViewMode.IconMode
    assert panel.movement() is QListView.Movement.Static
    assert panel.resizeMode() is QListView.ResizeMode.Adjust
    assert panel.isWrapping()
    assert panel.gridSize() == QSize(GRID_WIDTH, GRID_HEIGHT)
    assert panel.minimumWidth() >= GRID_WIDTH

    def columns() -> int:
        top = panel.visualItemRect(panel.item(0)).top()
        return sum(1 for row in range(panel.count()) if panel.visualItemRect(panel.item(row)).top() == top)

    window.splitter.setSizes([GRID_WIDTH + 40, 800])
    qtbot.waitUntil(lambda: columns() == 1, timeout=2000)
    window.splitter.setSizes([GRID_WIDTH * 3 + 40, 600])
    qtbot.waitUntil(lambda: columns() >= 3, timeout=2000)


def test_resizing_the_panel_does_not_rerender_loaded_thumbnails(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    qtbot.waitUntil(lambda: len(panel.loaded_pages()) == PAGES, timeout=5000)
    loaded = panel.loaded_pages()
    window.splitter.setSizes([GRID_WIDTH * 2 + 40, 700])
    window.splitter.setSizes([GRID_WIDTH + 40, 800])
    qtbot.wait(50)
    assert panel.loaded_pages() == loaded


def test_selection_modes_still_work_in_grid_mode(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    window.splitter.setSizes([GRID_WIDTH * 2 + 40, 700])
    qtbot.wait(50)
    _click(qtbot, panel, 0, NO_MODIFIER)
    _click(qtbot, panel, 3, CTRL)
    assert window.organize_tab.range_text() == "1, 4"
    _click(qtbot, panel, 2, SHIFT)
    assert window.organize_tab.range_text() == "3-4" or window.organize_tab.range_text() == "1, 3-4"


def test_panel_and_splitter_are_configured_for_live_resizing(qtbot: QtBot, tmp_path: Path) -> None:
    window, panel = _setup(qtbot, tmp_path)
    assert window.splitter.opaqueResize()
    assert window.splitter.handle(1).cursor().shape() == Qt.CursorShape.SplitHCursor
    assert panel.toolTip() == strings_es.Viewer.THUMBNAILS_TOOLTIP
    assert "Ctrl" in panel.toolTip() and "arrastrar" in panel.toolTip()
    assert len(strings_es.Ribbon.RANGE_TOOLTIP) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_stylesheet_styles_the_splitter_handle_with_hover() -> None:
    from ui.styles.loader import STYLESHEET_PATH

    sheet = STYLESHEET_PATH.read_text(encoding="utf-8")
    assert "QSplitter#viewerSplitter::handle:horizontal" in sheet
    assert "QSplitter#viewerSplitter::handle:horizontal:hover" in sheet
