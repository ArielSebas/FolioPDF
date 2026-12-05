"""Pulido de la Fase 3: resaltado sin bordes, diálogo de atajos, anchos del panel y soltar PDF."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDragEnterEvent, QDragLeaveEvent, QDropEvent, QImage
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from tests.unit.ui.test_search_and_toc import TIMEOUT_MS, _make_pdf, _open, _ready, _search, _window
from ui import strings_es
from ui.dialogs.shortcuts_dialog import ShortcutsDialog
from ui.main_window import MainWindow
from ui.viewer.side_panels import TOC_PANEL_WIDTH, VIEW_PAGES, VIEW_TOC
from ui.viewer.viewer_drop_area import ViewerDropArea

# -- 1. Resaltado ---------------------------------------------------------------------------------


def _grab(window: MainWindow) -> QImage:
    assert window.viewer is not None
    return window.viewer.viewport().grab().toImage().convertToFormat(QImage.Format.Format_RGB32)


def _is_tinted(color: QColor) -> bool:
    return color.red() > 235 and color.blue() < 200 and color.red() - color.blue() > 70


def _tint_box(image: QImage) -> tuple[int, int, int, int]:
    xs, ys = [], []
    for y in range(image.height()):
        for x in range(image.width()):
            if _is_tinted(image.pixelColor(x, y)):
                xs.append(x)
                ys.append(y)
    assert xs, "no se dibujó ningún resaltado"
    return min(xs), min(ys), max(xs), max(ys)


def _darkest(image: QImage, box: tuple[int, int, int, int]) -> int:
    left, top, right, bottom = box
    return min(
        image.pixelColor(x, y).red() + image.pixelColor(x, y).green() + image.pixelColor(x, y).blue()
        for y in range(top, bottom + 1)
        for x in range(left, right + 1)
    )


def test_highlight_is_a_soft_fill_without_border_and_keeps_text_sharp(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _window(qtbot)
    _open(qtbot, window, _make_pdf(tmp_path / "h.pdf", texts=["hola"]))
    assert window.viewer is not None
    qtbot.waitUntil(lambda: window.viewer is not None and window.viewer.render_key > 0, timeout=TIMEOUT_MS)
    qtbot.wait(150)
    plain = _grab(window)
    _search(qtbot, window, "hola")
    marked = _grab(window)
    left, top, right, bottom = _tint_box(marked)
    middle = (left + right) // 2
    # Sin trazo: el borde del relleno tiene el mismo color que su interior.
    assert marked.pixelColor(middle, top + 1) == marked.pixelColor(middle, top + 2)
    assert marked.pixelColor(left + 1, (top + bottom) // 2) == marked.pixelColor(left + 2, (top + bottom) // 2)
    # Esquinas redondeadas: el píxel de la esquina queda más claro que el relleno.
    assert marked.pixelColor(left, top).green() > marked.pixelColor(middle, top + 1).green()
    # Con Multiply el texto negro no se lava: lo más oscuro de la zona es igual que sin resaltar.
    assert _darkest(marked, (left, top, right, bottom)) <= _darkest(plain, (left, top, right, bottom)) + 25
    # La zona tiene un respiro alrededor de la palabra (más grande que el rectángulo del texto).
    assert right - left > 25 and bottom - top > 10


def test_active_match_is_stronger_than_inactive_ones_and_neither_has_a_dark_border(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _window(qtbot)
    _open(qtbot, window, _make_pdf(tmp_path / "h2.pdf", texts=["hola hola"]))
    _search(qtbot, window, "hola")
    image = _grab(window)
    greens = {
        image.pixelColor(x, y).green()
        for y in range(image.height())
        for x in range(image.width())
        if _is_tinted(image.pixelColor(x, y))
    }
    assert max(greens) >= 225  # amarillo suave (la inactiva)
    assert any(150 <= green < 205 for green in greens)  # ámbar más vivo (la activa)
    # El antiguo borde naranja oscuro (#c2410c) ya no existe.
    old_border = QColor("#c2410c")
    assert not any(
        abs(image.pixelColor(x, y).red() - old_border.red()) < 12
        and abs(image.pixelColor(x, y).green() - old_border.green()) < 12
        and abs(image.pixelColor(x, y).blue() - old_border.blue()) < 12
        for y in range(image.height())
        for x in range(image.width())
    )


def test_highlight_still_scales_with_zoom_and_follows_rotation(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    _open(qtbot, window, _make_pdf(tmp_path / "z.pdf", texts=["hola"], rotation=90))
    _search(qtbot, window, "hola")
    assert window.viewer is not None
    left, top, right, bottom = _tint_box(_grab(window))
    assert bottom - top > right - left  # la palabra se lee en vertical con la página girada
    window.viewer.set_zoom(20_000)
    assert window.search_controller is not None
    window.search_controller.next_match()  # vuelve a mostrar la coincidencia con el nuevo zoom
    l2, t2, r2, b2 = _tint_box(_grab(window))
    assert 1.6 < (b2 - t2) / (bottom - top) < 2.4


# -- 2. Diálogo de atajos -------------------------------------------------------------------------


def test_shortcuts_dialog_lists_every_shortcut_in_three_groups(qtbot: QtBot) -> None:
    dialog = ShortcutsDialog()
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "Atajos de teclado"
    titles = [label.text() for label in dialog.group_labels]
    assert titles == [
        "Visor y zoom",
        "Búsqueda",
        "Miniaturas y selección",
        "Unir e Imágenes a PDF",
    ]
    text = "\n".join(label.text() for label in dialog.findChildren(QLabel))
    expected = [
        "Ctrl+O",
        "Ctrl+P",
        "Ctrl++  (o Ctrl+=)",
        "Ctrl+-",
        "Ctrl + rueda del ratón",
        "Clic central + mover",
        "Ctrl+Shift+N",
        "Ctrl+F",
        "F3  /  Shift+F3",
        "Esc",
        "Ctrl + clic",
        "Shift + clic",
        "Arrastrar",
        "Ctrl + clic",
        "Shift + clic",
        "Arrastrar desde el fondo",
        "Arrastrar una tarjeta",
        "Supr  /  Backspace",
    ]
    assert [label.text() for label in dialog.key_labels] == expected
    for _title, entries in strings_es.Shortcuts.GROUPS:
        for keys, action in entries:
            assert keys in text and action in text
    assert dialog.close_button.text() == "Cerrar"


def test_ribbon_has_a_compact_shortcuts_button_next_to_the_help_button(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(qtbot)
    button = window.ribbon.shortcuts_button
    assert not button.icon().isNull()
    assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert button.width() <= 32 and button.height() <= 32
    assert button.mapTo(window, QPoint(0, 0)).x() < window.ribbon.about_button.mapTo(window, QPoint(0, 0)).x()
    shown: list[str] = []
    monkeypatch.setattr(ShortcutsDialog, "exec", lambda self: shown.append(self.windowTitle()) or 0)
    button.click()
    assert shown == ["Atajos de teclado"]
    window.set_operation_running(True)  # como «?», sigue disponible durante una operación
    assert button.isEnabled()
    button.click()
    assert len(shown) == 2


# -- 3. Anchos del panel Páginas / Índice ---------------------------------------------------------

TOC_LONG = "Un título de capítulo muy largo que no cabe en una sola línea del panel del índice"
TOC_ROWS = [[1, "Corto", 1], [1, TOC_LONG, 2], [2, "Sub", 3]]


def test_index_widens_the_panel_and_each_view_remembers_its_own_width(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC_ROWS)
    panels = window.side_panels
    splitter = window.splitter
    pages_width = splitter.sizes()[0]
    assert pages_width < TOC_PANEL_WIDTH
    panels.header.toc_tab.click()
    assert panels.current_view() == VIEW_TOC
    assert splitter.sizes()[0] == TOC_PANEL_WIDTH
    panels.header.pages_tab.click()
    assert splitter.sizes()[0] == pages_width  # vuelve a su ancho previo


def test_manual_resize_of_the_index_is_respected(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC_ROWS)
    panels, splitter = window.side_panels, window.splitter
    panels.header.toc_tab.click()
    splitter.setSizes([340, splitter.width() - 340])
    splitter.splitterMoved.emit(340, 1)  # como si la persona arrastrara el divisor
    panels.header.pages_tab.click()
    assert splitter.sizes()[0] != 340
    panels.header.toc_tab.click()
    assert splitter.sizes()[0] == 340
    assert panels.view_width(VIEW_TOC) == 340
    # Y el ancho de «Páginas» también se recuerda por separado.
    panels.header.pages_tab.click()
    splitter.setSizes([210, splitter.width() - 210])
    splitter.splitterMoved.emit(210, 1)
    panels.header.toc_tab.click()
    panels.header.pages_tab.click()
    assert splitter.sizes()[0] == 210
    assert panels.view_width(VIEW_TOC) == 340


def test_a_new_pdf_returns_to_pages_with_the_default_widths(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC_ROWS)
    panels, splitter = window.side_panels, window.splitter
    default = splitter.sizes()[0]
    panels.header.toc_tab.click()
    splitter.setSizes([400, splitter.width() - 400])
    splitter.splitterMoved.emit(400, 1)
    _open(qtbot, window, _make_pdf(tmp_path / "otro.pdf"))
    assert panels.current_view() == VIEW_PAGES
    assert splitter.sizes()[0] == default
    assert panels.view_width(VIEW_TOC) == TOC_PANEL_WIDTH


def test_index_items_have_full_title_tooltips_and_long_titles_wrap(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _ready(qtbot, tmp_path, toc=TOC_ROWS)
    panel, panels = window.side_panels.toc_panel, window.side_panels
    qtbot.waitUntil(lambda: panel.entry_count == 3, timeout=TIMEOUT_MS)
    panels.header.toc_tab.click()
    qtbot.wait(50)
    tree = panel.tree
    short, long = tree.topLevelItem(0), tree.topLevelItem(1)
    assert short is not None and long is not None
    assert TOC_LONG in long.toolTip(0) and "Corto" in short.toolTip(0)
    assert tree.wordWrap()
    assert tree.indentation() <= 12
    assert tree.horizontalScrollBar().maximum() == 0  # sin desplazamiento horizontal
    assert tree.visualItemRect(long).height() > tree.visualItemRect(short).height()
    assert len(panel.tree.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


# -- 4. Soltar un PDF sobre el visor --------------------------------------------------------------


class _Recent:
    def __init__(self) -> None:
        self.opened: list[Path] = []

    def record_opened(self, path: Path) -> tuple[Path, ...]:
        self.opened.append(path)
        return tuple(self.opened)

    def list_recent(self) -> tuple[Path, ...]:
        return tuple(self.opened)


def _mime(*paths: Path) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    return mime


def _enter(widget: QWidget, mime: QMimeData) -> QDragEnterEvent:
    event = QDragEnterEvent(
        QPointF(QPoint(8, 8)),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)
    return event


def _drop(widget: QWidget, mime: QMimeData) -> None:
    """Como en una soltada real: primero entra el arrastre y luego se suelta."""
    _enter(widget, mime)
    QApplication.sendEvent(
        widget,
        QDropEvent(
            QPointF(8, 8),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )


def _drop_window(qtbot: QtBot, tmp_path: Path) -> tuple[MainWindow, ViewerDropArea, _Recent]:
    window = _ready(qtbot, tmp_path)
    recent = _Recent()
    window._recent_files = recent  # type: ignore[assignment]
    assert window.viewer_drop_area is not None
    return window, window.viewer_drop_area, recent


def test_dropping_a_pdf_on_the_open_viewer_replaces_the_document_and_records_it(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, area, recent = _drop_window(qtbot, tmp_path)
    other = _make_pdf(tmp_path / "otro.pdf", texts=["uno", "dos"])
    mime = _mime(other)
    assert _enter(area, mime).isAccepted()
    assert not area.overlay.isHidden()  # aviso visual mientras se arrastra
    _drop(area, mime)
    assert area.overlay.isHidden()
    assert window.document_path == other
    assert recent.opened == [other]
    assert window.viewer is not None
    qtbot.waitUntil(lambda: window.viewer is not None and window.viewer.total_pages == 2, timeout=TIMEOUT_MS)


def test_drag_leave_hides_the_overlay(qtbot: QtBot, tmp_path: Path) -> None:
    _window_, area, _recent = _drop_window(qtbot, tmp_path)
    _enter(area, _mime(tmp_path / "doc.pdf"))
    assert not area.overlay.isHidden()
    QApplication.sendEvent(area, QDragLeaveEvent())
    assert area.overlay.isHidden()


def test_non_pdf_drops_are_ignored_and_mixed_drops_open_the_first_pdf(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, area, _recent = _drop_window(qtbot, tmp_path)
    original = window.document_path
    note, image = tmp_path / "nota.txt", tmp_path / "foto.png"
    note.write_text("x")
    image.write_bytes(b"x")
    assert not _enter(area, _mime(note, image)).isAccepted()
    assert area.overlay.isHidden()
    _drop(area, _mime(note, image))
    assert window.document_path == original
    first, second = _make_pdf(tmp_path / "a.pdf"), _make_pdf(tmp_path / "b.pdf")
    _drop(area, _mime(note, first, second))
    assert window.document_path == first


def test_drops_are_rejected_while_an_operation_is_running(qtbot: QtBot, tmp_path: Path) -> None:
    window, area, recent = _drop_window(qtbot, tmp_path)
    original = window.document_path
    other = _make_pdf(tmp_path / "otro.pdf")
    window.set_operation_running(True)
    assert not area.drops_enabled
    assert not _enter(area, _mime(other)).isAccepted()
    assert area.overlay.isHidden()
    _drop(area, _mime(other))
    area.pdfs_dropped.emit([other])  # ni siquiera por la señal
    assert window.document_path == original and recent.opened == []
    window.set_operation_running(False)
    assert area.drops_enabled
    _drop(area, _mime(other))
    assert window.document_path == other


def test_dropping_on_the_merge_list_keeps_adding_files_to_the_merge_queue(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, area, recent = _drop_window(qtbot, tmp_path)
    window.ribbon.setCurrentWidget(window.merge_tab)
    original = window.document_path
    one, two = _make_pdf(tmp_path / "m1.pdf"), _make_pdf(tmp_path / "m2.pdf")
    _drop(window.merge_tab.list_widget.viewport(), _mime(one, two))
    assert window.merge_tab.files() == [one, two]
    assert window.document_path == original and recent.opened == []
    assert area.overlay.isHidden()


def test_welcome_screen_still_handles_its_own_drops(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    pdf = _make_pdf(tmp_path / "w.pdf")
    window.welcome_view.handle_dropped([pdf])
    assert window.document_path == pdf
