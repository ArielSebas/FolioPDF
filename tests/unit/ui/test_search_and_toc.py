"""Búsqueda de texto (Ctrl+F), resaltados del visor e índice/marcadores del panel izquierdo."""
from __future__ import annotations

from pathlib import Path

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from domain.toc import TocEntry
from infrastructure.cache.lru_page_cache import LruPageCache
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.support.pdf_factory import PAGE_H, PAGE_W
from ui import strings_es
from ui.main_window import MainWindow
from ui.viewer.panel_splitter import PanelSplitter
from ui.viewer.side_panels import VIEW_PAGES, VIEW_TOC

TIMEOUT_MS = 10_000
PAGE_TEXTS = ["hola Mundo hola", "nada por aquí", "HOLA", "Hola final"]  # 4 coincidencias de «hola»


def _make_pdf(
    path: Path,
    texts: list[str] | None = None,
    toc: list[list[object]] | None = None,
    rotation: int = 0,
) -> Path:
    doc = pymupdf.open()
    for text in texts if texts is not None else PAGE_TEXTS:
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_text((72, 100), text, fontsize=18)
        page.set_rotation(rotation)
    if toc:
        doc.set_toc(toc)
    doc.save(str(path))
    doc.close()
    return path


def _window(qtbot: QtBot) -> MainWindow:
    adapter = PyMuPdfAdapter()
    window = MainWindow(
        validate_pdf=adapter.inspect,
        pdf_engine=adapter,
        page_cache=LruPageCache(20),
        show_message=lambda text: None,
    )
    qtbot.addWidget(window)
    window.resize(1100, 760)
    window.show()
    return window


def _open(qtbot: QtBot, window: MainWindow, path: Path) -> None:
    assert window.open_pdf(path)
    assert window.viewer is not None
    viewer = window.viewer
    qtbot.waitUntil(lambda: viewer.has_document() and viewer.total_pages > 0, timeout=TIMEOUT_MS)


def _ready(qtbot: QtBot, tmp_path: Path, **kwargs: object) -> MainWindow:
    window = _window(qtbot)
    _open(qtbot, window, _make_pdf(tmp_path / "doc.pdf", **kwargs))  # type: ignore[arg-type]
    return window


def _search(qtbot: QtBot, window: MainWindow, text: str) -> None:
    """Abre la barra y escribe ``text``; espera a que el contador deje de decir «Buscando…»."""
    assert window.search_bar is not None
    window.shortcut_find.activated.emit()
    window.search_bar.field.setText(text)
    bar = window.search_bar
    qtbot.waitUntil(
        lambda: bar.count_label.text() not in ("", strings_es.Search.SEARCHING), timeout=TIMEOUT_MS
    )


def _highlight_box(window: MainWindow) -> tuple[int, int, int, int] | None:
    """Caja (izq., arriba, ancho, alto) de los píxeles teñidos por el resaltado del viewport."""
    assert window.viewer is not None
    image = window.viewer.viewport().grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    xs: list[int] = []
    ys: list[int] = []
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.red() > 235 and color.blue() < 200 and color.green() > 150 and color.red() - color.blue() > 70:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


# -- botón y atajo ------------------------------------------------------------------------------


def test_search_button_needs_a_document_and_has_a_short_tooltip(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    button = window.home_tab.search_button
    assert button.text() == "Buscar"
    assert not button.isEnabled()
    assert not button.icon().isNull()
    _open(qtbot, window, _make_pdf(tmp_path / "doc.pdf"))
    assert button.isEnabled()
    assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert "Ctrl+F" in button.toolTip()


def test_ctrl_f_shortcut_is_registered_and_does_nothing_without_a_pdf(qtbot: QtBot) -> None:
    window = _window(qtbot)
    assert window.shortcut_find.key() == QKeySequence("Ctrl+F")
    assert window.shortcut_find_next.key() == QKeySequence("F3")
    assert window.shortcut_find_previous.key() == QKeySequence("Shift+F3")
    assert window.search_bar is not None and window.search_bar.isHidden()
    window.shortcut_find.activated.emit()
    assert window.search_bar.isHidden()


def test_bar_is_hidden_by_default_and_ctrl_f_opens_it_with_focus(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar = window.search_bar
    assert bar is not None and bar.isHidden()
    assert bar.field.placeholderText() == "Buscar en el documento..."
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=TIMEOUT_MS)
    window.shortcut_find.activated.emit()
    assert not bar.isHidden()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is bar.field, timeout=TIMEOUT_MS)
    assert bar.count_label.text() == ""


def test_search_button_opens_the_bar(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    assert window.search_bar is not None
    window.home_tab.search_button.click()
    assert not window.search_bar.isHidden()


def test_ctrl_f_again_selects_the_previous_text(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    _search(qtbot, window, "hola")
    assert window.search_bar is not None
    window.search_bar.field.deselect()
    window.shortcut_find.activated.emit()
    assert window.search_bar.field.selectedText() == "hola"


# -- contador y navegación --------------------------------------------------------------------


def test_counter_and_navigation_between_matches(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar, viewer, controller = window.search_bar, window.viewer, window.search_controller
    assert bar is not None and viewer is not None and controller is not None
    _search(qtbot, window, "hola")
    assert bar.count_label.text() == "1 de 4"
    assert viewer.current_page == 1
    bar.next_button.click()
    assert bar.count_label.text() == "2 de 4"
    bar.next_button.click()
    assert bar.count_label.text() == "3 de 4"
    assert viewer.current_page == 3  # saltó a la página de la coincidencia
    bar.next_button.click()
    assert bar.count_label.text() == "4 de 4" and viewer.current_page == 4
    bar.next_button.click()  # vuelve al principio
    assert bar.count_label.text() == "1 de 4" and viewer.current_page == 1
    bar.previous_button.click()  # y hacia atrás da la vuelta al final
    assert bar.count_label.text() == "4 de 4" and viewer.current_page == 4


def test_enter_and_shift_enter_and_f3_navigate(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar = window.search_bar
    assert bar is not None
    _search(qtbot, window, "hola")
    qtbot.keyClick(bar.field, Qt.Key.Key_Return)
    assert bar.count_label.text() == "2 de 4"
    qtbot.keyClick(bar.field, Qt.Key.Key_Enter)
    assert bar.count_label.text() == "3 de 4"
    qtbot.keyClick(bar.field, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert bar.count_label.text() == "2 de 4"
    window.shortcut_find_next.activated.emit()
    assert bar.count_label.text() == "3 de 4"
    window.shortcut_find_previous.activated.emit()
    assert bar.count_label.text() == "2 de 4"


def test_enter_right_after_typing_searches_immediately(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar = window.search_bar
    assert bar is not None
    window.shortcut_find.activated.emit()
    bar.field.setText("hola")
    qtbot.keyClick(bar.field, Qt.Key.Key_Return)  # sin esperar el retardo de escritura
    qtbot.waitUntil(lambda: bar.count_label.text() == "1 de 4", timeout=TIMEOUT_MS)


def test_no_results_and_empty_query_messages(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar, viewer = window.search_bar, window.viewer
    assert bar is not None and viewer is not None
    _search(qtbot, window, "zzzzqq")
    assert bar.count_label.text() == "Sin resultados"
    assert not viewer.has_search_highlights
    bar.next_button.click()  # sin coincidencias no pasa nada
    bar.field.setText("")
    qtbot.waitUntil(lambda: bar.count_label.text() == "", timeout=TIMEOUT_MS)


def test_search_starts_from_the_page_being_viewed(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar, viewer = window.search_bar, window.viewer
    assert bar is not None and viewer is not None
    viewer.go_to_page(3)
    _search(qtbot, window, "hola")
    assert bar.count_label.text() == "3 de 4"


# -- resaltados -------------------------------------------------------------------------------


def test_highlights_are_drawn_for_all_matches_and_cleared_on_close(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    viewer, controller = window.viewer, window.search_controller
    assert viewer is not None and controller is not None
    assert _highlight_box(window) is None
    _search(qtbot, window, "hola")
    assert viewer.has_search_highlights
    qtbot.waitUntil(lambda: _highlight_box(window) is not None, timeout=TIMEOUT_MS)
    controller.close_bar()
    assert not viewer.has_search_highlights
    assert _highlight_box(window) is None


def test_active_highlight_is_stronger_than_the_others(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    _search(qtbot, window, "hola")
    image = viewer.viewport().grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    greens = {
        image.pixelColor(x, y).green()
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).blue() < 200 and image.pixelColor(x, y).red() > 235
    }
    assert any(green >= 225 for green in greens)  # amarillo translúcido (coincidencias)
    assert any(150 <= green < 205 for green in greens)  # naranja (la activa)


def test_highlight_follows_the_zoom_level(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, texts=["hola"])
    viewer = window.viewer
    assert viewer is not None
    _search(qtbot, window, "hola")
    before = _highlight_box(window)
    assert before is not None
    viewer.set_zoom(20_000)
    after = _highlight_box(window)
    assert after is not None
    assert 1.7 < after[2] / before[2] < 2.3 and 1.7 < after[3] / before[3] < 2.3


def test_highlight_follows_page_rotation(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    _open(qtbot, window, _make_pdf(tmp_path / "rot.pdf", texts=["hola"], rotation=90))
    _search(qtbot, window, "hola")
    box = _highlight_box(window)
    assert box is not None
    assert box[3] > box[2]  # con la página girada 90° la palabra se lee en vertical


# -- cerrar y cambiar de PDF ---------------------------------------------------------------------


def test_escape_closes_the_bar_and_clears_the_state(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar, viewer, controller = window.search_bar, window.viewer, window.search_controller
    assert bar is not None and viewer is not None and controller is not None
    assert not window.shortcut_close_search.isEnabled()  # cerrada: Esc no se registra
    _search(qtbot, window, "hola")
    assert window.shortcut_close_search.isEnabled()
    assert window.shortcut_close_search.key() == QKeySequence("Esc")
    window.shortcut_close_search.activated.emit()
    assert bar.isHidden()
    assert controller.matches == () and controller.active_index == -1
    assert not viewer.has_search_highlights
    assert not window.shortcut_close_search.isEnabled()


def test_close_button_closes_the_bar(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar = window.search_bar
    assert bar is not None
    _search(qtbot, window, "hola")
    bar.close_button.click()
    assert bar.isHidden()


def test_reopening_the_bar_searches_again_with_the_previous_text(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar = window.search_bar
    assert bar is not None
    _search(qtbot, window, "hola")
    bar.close_button.click()
    window.shortcut_find.activated.emit()
    qtbot.waitUntil(lambda: bar.count_label.text() == "1 de 4", timeout=TIMEOUT_MS)


def test_opening_another_pdf_clears_the_search(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar, viewer, controller = window.search_bar, window.viewer, window.search_controller
    assert bar is not None and viewer is not None and controller is not None
    _search(qtbot, window, "hola")
    other = _make_pdf(tmp_path / "otro.pdf", texts=["hola", "hola"])
    _open(qtbot, window, other)
    assert bar.isHidden() and bar.query == ""
    assert bar.count_label.text() == ""
    assert controller.matches == ()
    assert not viewer.has_search_highlights
    window.shortcut_find.activated.emit()  # y se puede buscar en el nuevo documento
    bar.field.setText("hola")
    qtbot.waitUntil(lambda: bar.count_label.text() == "1 de 2", timeout=TIMEOUT_MS)


def test_a_late_result_of_the_previous_pdf_is_ignored(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    controller, service = window.search_controller, window.text_service
    assert controller is not None and service is not None
    window.shortcut_find.activated.emit()
    assert window.search_bar is not None
    window.search_bar.field.setText("hola")
    qtbot.keyClick(window.search_bar.field, Qt.Key.Key_Return)
    _open(qtbot, window, _make_pdf(tmp_path / "otro.pdf", texts=["adiós"]))
    service.flush()
    qtbot.wait(150)
    service.flush()
    assert controller.matches == ()
    assert window.viewer is not None and not window.viewer.has_search_highlights


# -- panel Páginas / Índice ----------------------------------------------------------------------

TOC = [[1, "Introducción", 1], [2, "Contexto", 2], [2, "Alcance", 3], [1, "Final", 4]]


def test_toggle_between_pages_and_index(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC)
    panels = window.side_panels
    header = panels.header
    assert panels.current_view() == VIEW_PAGES
    assert header.pages_tab.isChecked() and not header.toc_tab.isChecked()
    assert panels.view_stack.currentIndex() == 0
    header.toc_tab.click()
    assert panels.current_view() == VIEW_TOC
    assert panels.view_stack.currentWidget() is panels.toc_panel
    assert header.toc_tab.isChecked() and not header.pages_tab.isChecked()
    header.pages_tab.click()
    assert panels.current_view() == VIEW_PAGES
    # Los botones de siempre siguen ahí.
    assert header.hide_button.isEnabled() and header.view_button.isEnabled()
    assert header.hide_button.toolTip() == strings_es.Viewer.PANEL_HIDE_PAGES


def test_index_shows_the_hierarchy_of_the_bookmarks(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC)
    panel = window.side_panels.toc_panel
    qtbot.waitUntil(lambda: panel.entry_count == 4, timeout=TIMEOUT_MS)
    assert not panel.is_empty_message_visible
    top = [panel.tree.topLevelItem(i) for i in range(panel.tree.topLevelItemCount())]
    assert [item.text(0) for item in top if item is not None] == ["Introducción", "Final"]
    first = top[0]
    assert first is not None and first.childCount() == 2
    child = first.child(0)
    assert child is not None and child.text(0) == "Contexto"


def test_clicking_an_index_entry_goes_to_its_page(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC)
    panel, viewer = window.side_panels.toc_panel, window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: panel.entry_count == 4, timeout=TIMEOUT_MS)
    last = panel.tree.topLevelItem(1)
    assert last is not None and last.text(0) == "Final"
    panel.tree.itemClicked.emit(last, 0)
    assert viewer.current_page == 4
    nested = panel.tree.topLevelItem(0)
    assert nested is not None
    child = nested.child(1)
    assert child is not None and child.text(0) == "Alcance"
    panel.tree.itemClicked.emit(child, 0)
    assert viewer.current_page == 3


def test_clicking_an_entry_with_the_document_hidden_shows_it_again(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC)
    panel, panels = window.side_panels.toc_panel, window.side_panels
    qtbot.waitUntil(lambda: panel.entry_count == 4, timeout=TIMEOUT_MS)
    panels.show_toc_view()
    panels.splitter.hide_document()
    assert panels.splitter.state() == PanelSplitter.DOCUMENT_HIDDEN
    item = panel.tree.topLevelItem(1)
    assert item is not None
    panel.tree.itemClicked.emit(item, 0)
    assert panels.splitter.document_visible()
    assert window.viewer is not None and window.viewer.current_page == 4


def test_grid_button_from_the_index_switches_to_pages_and_expands_the_grid(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC)
    panels = window.side_panels
    panels.header.toc_tab.click()
    panels.header.view_button.click()
    assert panels.current_view() == VIEW_PAGES
    assert panels.splitter.state() == PanelSplitter.DOCUMENT_HIDDEN
    panels.header.view_button.click()  # un segundo clic vuelve a mostrar el documento
    assert panels.splitter.document_visible()


def test_pdf_without_bookmarks_shows_a_discreet_message(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    panel = window.side_panels.toc_panel
    window.side_panels.header.toc_tab.click()
    qtbot.waitUntil(lambda: panel.is_empty_message_visible, timeout=TIMEOUT_MS)
    assert panel.empty_label.text() == "Este documento no tiene índice"
    assert panel.empty_label.alignment() & Qt.AlignmentFlag.AlignCenter
    assert panel.entry_count == 0


def test_opening_a_new_pdf_refreshes_the_index_and_returns_to_pages(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC)
    panel, panels = window.side_panels.toc_panel, window.side_panels
    qtbot.waitUntil(lambda: panel.entry_count == 4, timeout=TIMEOUT_MS)
    panels.header.toc_tab.click()
    other = _make_pdf(tmp_path / "otro.pdf", texts=["a", "b"], toc=[[1, "Solo uno", 2]])
    _open(qtbot, window, other)
    assert panels.current_view() == VIEW_PAGES
    qtbot.waitUntil(lambda: panel.entry_count == 1, timeout=TIMEOUT_MS)
    only = panel.tree.topLevelItem(0)
    assert only is not None and only.text(0) == "Solo uno"
    third = _make_pdf(tmp_path / "sin_indice.pdf")
    _open(qtbot, window, third)
    qtbot.waitUntil(lambda: panel.is_empty_message_visible, timeout=TIMEOUT_MS)


def test_toc_panel_hierarchy_ignores_inconsistent_levels(qtbot: QtBot) -> None:
    from ui.viewer.toc_panel import TocPanel

    panel = TocPanel()
    qtbot.addWidget(panel)
    panel.set_entries(
        [
            TocEntry(level=1, title="A", page_index=0),
            TocEntry(level=3, title="B", page_index=1),  # salto de nivel: cuelga de A
            TocEntry(level=2, title="C", page_index=2),
        ]
    )
    assert panel.entry_count == 3
    root = panel.tree.topLevelItem(0)
    assert root is not None and root.childCount() == 2
    panel.clear()
    assert panel.is_empty_message_visible and panel.entry_count == 0


def test_stylesheet_styles_the_new_widgets() -> None:
    from ui.styles.loader import read_stylesheet

    sheet = read_stylesheet()
    for selector in (
        "QToolButton#panelViewTab:checked",
        "QTreeWidget#tocTree",
        "QLabel#tocEmptyLabel",
        "QWidget#searchBar",
        "QToolButton#searchBarButton",
    ):
        assert selector in sheet


def test_all_new_tooltips_are_short(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path)
    bar = window.search_bar
    assert bar is not None
    for tool in strings_es.Search.TOOLS:
        assert len(tool.tooltip_with_shortcut()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    for button in (bar.previous_button, bar.next_button, bar.close_button):
        assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    header = window.side_panels.header
    for button in (header.pages_tab, header.toc_tab):
        assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_shortcuts_dialog_documents_the_search_keys() -> None:
    documented = dict(dict(strings_es.Shortcuts.GROUPS)[strings_es.Shortcuts.GROUP_SEARCH])
    assert documented["Ctrl+F"] == "Buscar texto en el documento"
    assert "Coincidencia siguiente" in documented["F3  /  Shift+F3"]
    assert documented["Esc"] == "Cerrar la búsqueda"
