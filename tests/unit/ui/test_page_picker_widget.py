"""Selector visual de páginas: clics, Shift + clic, texto sincronizado, miniaturas diferidas y
diálogos que lo integran (Word, PDF a imágenes y Detectar texto)."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from domain.page_range import format_page_selection
from ui import strings_es
from ui.dialogs.image_export_dialog import ImageExportDialog
from ui.dialogs.searchable_choice import SearchableChoice
from ui.dialogs.searchable_options_dialog import SearchableOptionsDialog
from ui.dialogs.word_options_dialog import WordOptionsDialog
from ui.widgets.page_picker_widget import PagePickerWidget, band_between, initial_selection

LEFT = Qt.MouseButton.LeftButton
NO_MOD = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
CTRL = Qt.KeyboardModifier.ControlModifier


class _Handle:
    def __init__(self, pages: int) -> None:
        self.info = PdfInfo(pages, False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    def __init__(self, pages: int) -> None:
        self.pages = pages
        self.handles: list[_Handle] = []
        self.rendered: list[int] = []
        self.threads: set[str] = set()

    def open(self, path: Path) -> _Handle:
        handle = _Handle(self.pages)
        self.handles.append(handle)
        return handle

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return 200.0, 280.0

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        self.threads.add(threading.current_thread().name)
        self.rendered.append(index)
        return RenderedPage(index, zoom_key, 20, 28, b"\x80" * (20 * 28 * 3))


def _make(
    qtbot: QtBot, total: int = 12, *, edit: bool = True, engine: _Engine | None = None
) -> tuple[PagePickerWidget, QLineEdit]:
    picker = PagePickerWidget(
        total, engine, Path("d.pdf") if engine is not None else None  # type: ignore[arg-type]
    )
    qtbot.addWidget(picker)
    field = QLineEdit()
    qtbot.addWidget(field)
    if edit:
        picker.bind_line_edit(field)
    picker.resize(520, 360)
    picker.show()
    QApplication.processEvents()
    return picker, field


def _click(picker: PagePickerWidget, page: int, modifier: Qt.KeyboardModifier = NO_MOD) -> None:
    rect = picker.grid.visualItemRect(picker.grid.item(page))
    assert rect.isValid() and picker.grid.viewport().rect().intersects(rect), f"página {page + 1}"
    QTest.mouseClick(picker.grid.viewport(), LEFT, modifier, rect.center())


# -- clics ---------------------------------------------------------------------------------------
def test_click_toggles_a_page_and_writes_the_compact_range(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    _click(picker, 0)
    assert picker.selected_pages() == [0] and field.text() == "1"
    _click(picker, 1)
    _click(picker, 2)
    _click(picker, 4)
    assert picker.selected_pages() == [0, 1, 2, 4]
    assert field.text() == "1-3, 5"
    _click(picker, 1)  # un segundo clic la quita
    assert picker.selected_pages() == [0, 2, 4] and field.text() == "1, 3, 5"
    for page in (0, 2, 4):
        _click(picker, page)
    assert picker.selected_pages() == [] and field.text() == ""


def test_ctrl_click_works_like_a_plain_click(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    _click(picker, 0)
    _click(picker, 3, CTRL)
    assert picker.selected_pages() == [0, 3] and field.text() == "1, 4"


def test_shift_click_marks_a_range_from_the_last_clicked_page(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    _click(picker, 2)
    _click(picker, 6, SHIFT)
    assert picker.selected_pages() == [2, 3, 4, 5, 6]
    assert field.text() == "3-7"
    _click(picker, 0, SHIFT)  # también hacia atrás, desde el mismo ancla
    assert picker.selected_pages() == [0, 1, 2, 3, 4, 5, 6]
    assert field.text() == "1-7"


def test_shift_click_without_anchor_selects_only_that_page(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    _click(picker, 5, SHIFT)
    assert picker.selected_pages() == [5] and field.text() == "6"


def test_all_and_clear_buttons(qtbot: QtBot) -> None:
    picker, field = _make(qtbot, 6)
    assert picker.all_button.text() == "Todas" and picker.clear_button.text() == "Limpiar"
    assert picker.all_button.toolTip() and len(picker.all_button.toolTip()) <= 80
    assert not picker.clear_button.isEnabled()
    picker.all_button.click()
    assert picker.selected_pages() == list(range(6)) and field.text() == "1-6"
    assert not picker.all_button.isEnabled() and picker.clear_button.isEnabled()
    picker.clear_button.click()
    assert picker.selected_pages() == [] and field.text() == ""
    assert picker.count_label.text() == strings_es.PagePicker.COUNT_NONE


# -- recuadro de arrastre -------------------------------------------------------------------------
def _drag(picker: PagePickerWidget, start: QPoint, end: QPoint, modifier: Qt.KeyboardModifier = NO_MOD) -> list[QRect | None]:
    """Arrastre real con el ratón; devuelve el recuadro visible en cada paso."""
    view = picker.grid.viewport()
    QTest.mousePress(view, LEFT, modifier, start)
    bands: list[QRect | None] = []
    for step in range(1, 11):
        point = QPoint(
            start.x() + (end.x() - start.x()) * step // 10,
            start.y() + (end.y() - start.y()) * step // 10,
        )
        QTest.mouseMove(view, point)
        bands.append(picker.grid.band_rect())
    QTest.mouseRelease(view, LEFT, modifier, end)
    return bands


def _visually_marked(picker: PagePickerWidget) -> list[int]:
    return [row for row in range(picker.grid.count()) if picker.grid.item(row).isSelected()]


def test_band_from_bottom_right_starts_at_the_click_and_updates_selection_and_text(
    qtbot: QtBot,
) -> None:
    picker, field = _make(qtbot)
    grid = picker.grid
    first = grid.visualItemRect(grid.item(1))
    last = next(  # una tarjeta de la fila siguiente, dos columnas más a la derecha
        grid.visualItemRect(grid.item(row))
        for row in range(grid.count())
        if grid.visualItemRect(grid.item(row)).top() > first.bottom()
        and grid.visualItemRect(grid.item(row)).left() > first.right() + first.width()
    )
    start = QPoint(last.right() - 3, last.bottom() - 3)  # abajo a la derecha
    end = QPoint(first.left() + 3, first.top() + 3)  # hacia arriba a la izquierda
    bands = _drag(picker, start, end)
    assert bands[0] is not None
    for band in bands:
        assert band is not None
        assert band.bottomRight() == start  # nace en el clic (abajo a la derecha), no en 0,0
        assert not band.contains(QPoint(0, 0))
    expected = [
        row for row in range(grid.count())
        if band_between(end, start).intersects(grid.visualItemRect(grid.item(row)))
    ]
    assert len(expected) >= 4
    assert picker.selected_pages() == expected
    assert _visually_marked(picker) == expected  # nada marcado en Qt sin estar en la selección
    assert field.text() == format_page_selection(expected, 12)
    assert grid.band_rect() is None  # al soltar desaparece


def test_band_live_updates_and_shrinking_unmarks_pages(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    grid = picker.grid
    a, d = grid.visualItemRect(grid.item(0)), grid.visualItemRect(grid.item(3))
    view = grid.viewport()
    start = QPoint(a.left() + 2, a.center().y())
    QTest.mousePress(view, LEFT, NO_MOD, start)
    QTest.mouseMove(view, QPoint(start.x() + 10, start.y()))
    QTest.mouseMove(view, QPoint(d.center().x(), start.y()))
    assert picker.selected_pages() == [0, 1, 2, 3] and field.text() == "1-4"
    QTest.mouseMove(view, QPoint(grid.visualItemRect(grid.item(1)).center().x(), start.y()))
    assert picker.selected_pages() == [0, 1] and field.text() == "1-2"  # en vivo, también al encoger
    QTest.mouseRelease(view, LEFT, NO_MOD, QPoint(grid.visualItemRect(grid.item(1)).center().x(), start.y()))
    assert _visually_marked(picker) == [0, 1]


def test_band_from_empty_background_and_ctrl_band_keeps_previous_pages(qtbot: QtBot) -> None:
    picker, field = _make(qtbot, 3)  # una sola fila: el resto del viewport es fondo vacío
    grid = picker.grid
    _click(picker, 0)
    third = grid.visualItemRect(grid.item(2))
    start = QPoint(third.right() + 40, third.bottom() + 30)
    assert grid.itemAt(start) is None
    _drag(picker, start, third.center(), CTRL)
    assert picker.selected_pages() == [0, 2] and field.text() == "1, 3"
    _drag(picker, start, third.center())  # sin Ctrl reemplaza la selección
    assert picker.selected_pages() == [2] and _visually_marked(picker) == [2]


def test_a_tiny_movement_is_still_a_click(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    center = picker.grid.visualItemRect(picker.grid.item(4)).center()
    view = picker.grid.viewport()
    QTest.mousePress(view, LEFT, NO_MOD, center)
    QTest.mouseMove(view, center + QPoint(1, 1))
    QTest.mouseRelease(view, LEFT, NO_MOD, center + QPoint(1, 1))
    assert picker.selected_pages() == [4] and field.text() == "5"


def test_keyboard_cannot_mark_pages_behind_the_pickers_back(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    picker.grid.setFocus()
    QTest.keyClick(picker.grid, Qt.Key.Key_Right)
    QTest.keyClick(picker.grid, Qt.Key.Key_Space)
    QTest.keyClick(picker.grid, Qt.Key.Key_A, CTRL)
    assert _visually_marked(picker) == picker.selected_pages() == [] and field.text() == ""

# -- texto -> miniaturas -----------------------------------------------------------------------
def test_typing_a_valid_range_marks_the_thumbnails_live(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    field.setText("2-4, 7")
    assert picker.selected_pages() == [1, 2, 3, 6]
    assert picker.count_label.text() == "4 de 12 páginas elegidas"
    field.setText("")
    assert picker.selected_pages() == []


def test_incomplete_or_invalid_text_keeps_the_previous_selection(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    field.setText("1-3")
    for text in ("1-", "3-1", "99", "1,,"):
        field.setText(text)
        assert picker.selected_pages() == [0, 1, 2], text
        assert field.text() == text  # el picker no reescribe lo que la persona teclea
    field.setText("5")
    assert picker.selected_pages() == [4]


def test_text_and_clicks_do_not_echo_each_other(qtbot: QtBot) -> None:
    picker, field = _make(qtbot)
    edits: list[str] = []
    field.textChanged.connect(edits.append)
    field.setText("3-5")
    assert edits == ["3-5"]  # escribir no vuelve a formatear el campo
    _click(picker, 0)
    assert edits == ["3-5", "1, 3-5"]  # un clic escribe una sola vez


def test_bind_reads_the_text_already_in_the_field(qtbot: QtBot) -> None:
    field = QLineEdit("2-3")
    qtbot.addWidget(field)
    picker = PagePickerWidget(6)
    qtbot.addWidget(picker)
    picker.bind_line_edit(field)
    assert picker.selected_pages() == [1, 2]


def test_set_range_text_reports_validity(qtbot: QtBot) -> None:
    picker, _field = _make(qtbot, edit=False)
    assert picker.set_range_text("1-2")
    assert not picker.set_range_text("0")
    assert not picker.set_range_text("13")
    assert picker.selected_pages() == [0, 1]
    assert picker.set_range_text("  ") and picker.selected_pages() == []


# -- selección inicial desde el visor -----------------------------------------------------------
def test_initial_selection_needs_two_or_more_valid_pages() -> None:
    assert initial_selection([4, 2, 3], 10) == [2, 3, 4]
    assert initial_selection([4], 10) == []  # una sola página = solo la actual
    assert initial_selection([], 10) == []
    assert initial_selection([1, 99, -1], 10) == []  # fuera de rango se ignora
    assert initial_selection([1, 2, 99], 10) == [1, 2]


def test_dialogs_prefill_the_range_from_the_viewer_selection(qtbot: QtBot) -> None:
    word = WordOptionsDialog(10, initial_pages=[0, 1, 2, 4])
    image = ImageExportDialog(10, initial_pages=[0, 1, 2, 4])
    searchable = SearchableOptionsDialog(10, initial_pages=[0, 1, 2, 4])
    for dialog in (word, image, searchable):
        qtbot.addWidget(dialog)
        assert dialog.range_edit.text() == "1-3, 5"
        assert dialog.page_picker.selected_pages() == [0, 1, 2, 4]
    assert word.choice().range_text == "1-3, 5"
    assert searchable.choice() == SearchableChoice("1-3, 5")
    single = ImageExportDialog(10, initial_pages=[3])
    qtbot.addWidget(single)
    assert single.range_edit.text() == "" and single.page_picker.selected_pages() == []


# -- miniaturas diferidas --------------------------------------------------------------------------
def test_thumbnails_load_lazily_off_the_ui_thread(qtbot: QtBot) -> None:
    engine = _Engine(300)
    picker, _field = _make(qtbot, 300, engine=engine)
    qtbot.waitUntil(lambda: picker.loaded_thumbnails() > 0, timeout=5000)
    picker.wait_for_thumbnails()
    assert 0 < picker.loaded_thumbnails() < 300  # solo lo visible, no todo el documento
    assert threading.current_thread().name not in engine.threads
    assert len(engine.handles) == 1 and not engine.handles[0].closed  # un solo manejador, abierto
    picker.shutdown()
    assert all(handle.closed for handle in engine.handles)  # y cerrado al terminar
    assert not picker.grid.item(299).icon().isNull()  # el marcador gris ya está puesto
    visible = picker.visible_rows(0)
    assert visible and set(visible) <= set(range(300))


def test_scrolling_loads_the_newly_visible_pages(qtbot: QtBot) -> None:
    engine = _Engine(300)
    picker, _field = _make(qtbot, 300, engine=engine)
    qtbot.waitUntil(lambda: picker.loaded_thumbnails() > 0, timeout=5000)
    picker.wait_for_thumbnails()
    assert 250 not in engine.rendered
    bar = picker.grid.verticalScrollBar()
    bar.setValue(bar.maximum())
    qtbot.waitUntil(lambda: 299 in engine.rendered, timeout=5000)
    picker.wait_for_thumbnails()
    assert not picker.grid.item(299).icon().isNull()


def test_shutdown_stops_pending_work_and_closes_handles(qtbot: QtBot) -> None:
    engine = _Engine(400)
    picker, _field = _make(qtbot, 400, engine=engine)
    picker.load_visible()
    picker.shutdown()
    count = len(engine.rendered)
    QApplication.processEvents()
    QTest.qWait(150)
    assert len(engine.rendered) == count  # nada se pide después de cerrar
    assert all(handle.closed for handle in engine.handles)


def test_closing_a_dialog_discards_the_thumbnail_jobs(qtbot: QtBot) -> None:
    engine = _Engine(400)
    dialog = SearchableOptionsDialog(400, engine=engine, source=Path("d.pdf"))  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.page_picker.load_visible()
    dialog.reject()
    count = len(engine.rendered)
    QTest.qWait(150)
    assert len(engine.rendered) == count
    assert all(handle.closed for handle in engine.handles)


def test_without_engine_the_picker_shows_numbered_placeholders(qtbot: QtBot) -> None:
    picker, _field = _make(qtbot, 5)
    assert [picker.grid.item(i).text() for i in range(5)] == ["1", "2", "3", "4", "5"]
    assert picker.loaded_thumbnails() == 0
    assert not picker.grid.item(0).icon().isNull()


# -- layouts: solo la cuadrícula se estira -----------------------------------------------------------
def _grid_is_the_only_stretch(dialog: QWidget, picker: PagePickerWidget) -> bool:
    layout = dialog.layout()
    assert layout is not None
    stretching = [
        layout.itemAt(index).widget()
        for index in range(layout.count())
        if layout.stretch(index) > 0  # type: ignore[attr-defined]
    ]
    return stretching == [picker]


def test_searchable_dialog_concentrates_the_stretch_in_the_grid(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(12)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert _grid_is_the_only_stretch(dialog, dialog.page_picker)
    controls: list[QWidget] = [
        dialog.range_edit,
        dialog.explanation_label,
        dialog.note_label,
        dialog.buttons,
        dialog.page_picker.all_button,
    ]
    before = [widget.height() for widget in controls]
    grid_before = dialog.page_picker.grid.height()
    dialog.resize(dialog.width() + 60, dialog.height() + 140)
    QApplication.processEvents()
    assert [widget.height() for widget in controls] == before
    assert dialog.page_picker.grid.height() >= grid_before + 100


def test_word_and_image_dialogs_use_the_picker_as_their_only_stretch(qtbot: QtBot) -> None:
    word = WordOptionsDialog(10, [1, 2])
    image = ImageExportDialog(10)
    for dialog in (word, image):
        qtbot.addWidget(dialog)
        assert _grid_is_the_only_stretch(dialog, dialog.page_picker)


# -- «Detectar texto (escaneados)» -------------------------------------------------------------------------------
def test_searchable_dialog_texts_and_choice(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(8)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.windowTitle() == "Detectar texto (escaneados)"
    assert dialog.explanation_label.text() == (
        "Convierte páginas escaneadas (imágenes) en un PDF donde puedes copiar y buscar "
        "texto, sin cambiar su aspecto."
    )
    assert "el resto del documento se conserva intacto" in dialog.note_label.text()
    labels = [label.text() for label in dialog.findChildren(QWidget) if hasattr(label, "text")]
    assert "Páginas (vacío = todas):" in labels
    assert dialog.choice() == SearchableChoice(None)  # vacío = todas
    dialog.range_edit.setText(" 2-3 ")
    assert dialog.choice() == SearchableChoice("2-3")
    assert dialog.page_picker.selected_pages() == [1, 2]


def test_searchable_dialog_rejects_a_range_outside_the_document(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(8)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.range_edit.setText("20")
    dialog.accept()
    assert dialog.result() == 0 and dialog.error_label.text()
    dialog.range_edit.setText("3")
    dialog.accept()
    assert dialog.result() == 1


def test_searchable_explanation_wraps_without_clipping(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(8)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    label = dialog.explanation_label
    assert label.wordWrap()
    assert label.height() >= label.heightForWidth(label.width())  # todo el texto cabe
    assert label.width() <= dialog.width()
    assert strings_es.SearchableDialog.EXPLANATION.startswith("Convierte páginas escaneadas")


def test_help_text_uses_shift_like_the_shortcuts_dialog(qtbot: QtBot) -> None:
    picker, _field = _make(qtbot)
    assert picker.hint_label.text() == "Haz clic en las páginas que quieras. Con Shift + clic marcas un rango."
    assert "Mayús" not in picker.hint_label.text()
    assert strings_es.PagePicker.ITEM_TOOLTIP == "Clic: elegir o quitar. Shift + clic: marcar un rango"
    keys = [key for _group, rows in strings_es.Shortcuts.GROUPS for key, _action in rows]
    assert "Shift + clic" in keys
