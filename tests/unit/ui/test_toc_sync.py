"""El Índice resalta la entrada de la página visible, sin volver a navegar (sin bucles)."""
from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from domain.toc import TocEntry
from tests.unit.ui.test_search_and_toc import TIMEOUT_MS, _ready
from ui.main_window import MainWindow
from ui.viewer.toc_panel import TocPanel

TOC = [[1, "Introducción", 1], [2, "Contexto", 2], [2, "Alcance", 3], [1, "Final", 4]]


def _panel_ready(qtbot: QtBot, tmp_path: Path, toc: list[list[object]], pages: int = 4) -> MainWindow:
    texts = [f"página {n}" for n in range(1, pages + 1)]
    window = _ready(qtbot, tmp_path, toc=toc, texts=texts)
    panel = window.side_panels.toc_panel
    qtbot.waitUntil(lambda: panel.entry_count == len(toc), timeout=TIMEOUT_MS)
    return window


def _entry(title: str, page_index: int, level: int = 1) -> TocEntry:
    return TocEntry(level=level, title=title, page_index=page_index)


def test_going_to_a_page_highlights_the_last_entry_up_to_that_page(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _panel_ready(qtbot, tmp_path, TOC)
    panel, viewer = window.side_panels.toc_panel, window.viewer
    assert viewer is not None
    viewer.go_to_page(3)
    assert panel.highlighted_title() == "Alcance"
    viewer.go_to_page(4)
    assert panel.highlighted_title() == "Final"
    viewer.go_to_page(2)
    assert panel.highlighted_title() == "Contexto"
    viewer.go_to_page(1)
    assert panel.highlighted_title() == "Introducción"


def test_highlight_uses_tree_order_when_several_entries_share_a_page(qtbot: QtBot) -> None:
    panel = TocPanel()
    qtbot.addWidget(panel)
    panel.set_entries([_entry("A", 0), _entry("B", 0), _entry("C", 2), _entry("D", 3)])
    panel.highlight_page(2)
    assert panel.highlighted_title() == "B"  # la última en orden con página <= 2
    panel.highlight_page(3)
    assert panel.highlighted_title() == "C"
    panel.highlight_page(9)
    assert panel.highlighted_title() == "D"


def test_no_highlight_before_the_first_entry_and_after_clear(qtbot: QtBot) -> None:
    panel = TocPanel()
    qtbot.addWidget(panel)
    panel.set_entries([_entry("Capítulo", 2)])
    panel.highlight_page(1)
    assert panel.highlighted_title() is None
    panel.highlight_page(3)
    assert panel.highlighted_title() == "Capítulo"
    panel.highlight_page(1)  # al volver antes de la primera entrada se quita la marca
    assert panel.highlighted_title() is None
    panel.clear()
    panel.highlight_page(5)
    assert panel.highlighted_title() is None


def test_highlighting_never_requests_a_page_nor_moves_the_document(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _panel_ready(qtbot, tmp_path, TOC)
    panel, viewer = window.side_panels.toc_panel, window.viewer
    assert viewer is not None
    requested: list[int] = []
    panel.page_requested.connect(requested.append)
    changes: list[int] = []
    viewer.current_page_changed.connect(changes.append)
    viewer.go_to_page(3)
    after_go = (viewer.current_page, viewer.verticalScrollBar().value(), list(changes))
    for page in (3, 3, 2, 3):
        panel.highlight_page(page)  # llamar al resaltado no navega
    assert requested == []
    assert (viewer.current_page, viewer.verticalScrollBar().value()) == after_go[:2]
    assert changes == after_go[2]  # el visor no emitió nada más por el resaltado


def test_scrolling_the_viewer_updates_the_index(qtbot: QtBot, tmp_path: Path) -> None:
    window = _panel_ready(qtbot, tmp_path, TOC)
    panel, viewer = window.side_panels.toc_panel, window.viewer
    assert viewer is not None
    bar = viewer.verticalScrollBar()
    bar.setValue(bar.maximum())
    qtbot.waitUntil(lambda: panel.highlighted_title() == "Final", timeout=TIMEOUT_MS)
    bar.setValue(0)
    qtbot.waitUntil(lambda: panel.highlighted_title() == "Introducción", timeout=TIMEOUT_MS)


def test_navigation_bar_and_thumbnails_also_update_the_index(qtbot: QtBot, tmp_path: Path) -> None:
    window = _panel_ready(qtbot, tmp_path, TOC)
    panel, viewer = window.side_panels.toc_panel, window.viewer
    assert viewer is not None and window.thumbnails is not None
    window.home_tab.nav_bar.page_requested.emit(3)
    assert viewer.current_page == 3 and panel.highlighted_title() == "Alcance"
    window.thumbnails.page_requested.emit(2)
    assert panel.highlighted_title() == "Contexto"
    window.thumbnails.page_activated.emit(4)
    assert panel.highlighted_title() == "Final"


def test_clicking_an_entry_keeps_that_entry_marked(qtbot: QtBot, tmp_path: Path) -> None:
    toc: list[list[object]] = [[1, "Uno", 1], [1, "Dos", 1], [1, "Tres", 3]]
    window = _panel_ready(qtbot, tmp_path, toc)
    panel, viewer = window.side_panels.toc_panel, window.viewer
    assert viewer is not None
    first = panel.tree.topLevelItem(0)
    assert first is not None and first.text(0) == "Uno"
    panel.tree.setCurrentItem(first)  # como en un clic real: primero se marca la fila
    panel.tree.itemClicked.emit(first, 0)  # el clic va a la página 1 y no salta a «Dos»
    assert viewer.current_page == 1
    assert panel.highlighted_title() == "Uno"


def test_active_entry_inside_a_collapsed_branch_is_revealed(qtbot: QtBot, tmp_path: Path) -> None:
    toc: list[list[object]] = [[1, "Cap", 1], [2, "Sec", 1], [3, "Subsección", 3], [1, "Fin", 4]]
    window = _panel_ready(qtbot, tmp_path, toc)
    panel, viewer = window.side_panels.toc_panel, window.viewer
    assert viewer is not None
    section = panel.tree.topLevelItem(0).child(0)  # type: ignore[union-attr]
    assert section is not None and not section.isExpanded()  # solo el primer nivel abre
    viewer.go_to_page(3)
    assert section.isExpanded()
    assert panel.highlighted_title() == "Subsección"
    current = panel.tree.currentItem()
    assert current is not None
    rect = panel.tree.visualItemRect(current)
    assert rect.isValid() and not rect.isEmpty()


def test_index_is_marked_after_it_finishes_loading(qtbot: QtBot, tmp_path: Path) -> None:
    window = _panel_ready(qtbot, tmp_path, TOC)
    panel = window.side_panels.toc_panel
    assert panel.highlighted_title() == "Introducción"  # la página 1 ya estaba visible
