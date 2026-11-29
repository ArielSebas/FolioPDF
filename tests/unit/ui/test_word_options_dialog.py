"""Diálogo de PDF a Word con el selector visual de páginas escaneadas."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QRadioButton, QWidget
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from domain.ocr_selection import OcrMode
from ui import strings_es
from ui.dialogs.word_choice import WordChoice
from ui.dialogs.word_options_dialog import WordOptionsDialog
from ui.viewer.thumbnail_panel import THUMB_HEIGHT, THUMB_WIDTH
from ui.widgets.scanned_pages_picker import ScannedPagesPicker

TOTAL = 12
SCANNED = [1, 2, 5, 8, 9]


class _Handle:
    def __init__(self, pages: int) -> None:
        self.info = PdfInfo(pages, False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    def __init__(self, pages: int = TOTAL, delay_s: float = 0.0) -> None:
        self.pages = pages
        self.delay_s = delay_s
        self.handles: list[_Handle] = []
        self.threads: set[str] = set()
        self.rendered: list[int] = []

    def open(self, path: Path) -> _Handle:
        handle = _Handle(self.pages)
        self.handles.append(handle)
        return handle

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return 200.0, 280.0

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        self.threads.add(threading.current_thread().name)
        if self.delay_s:
            time.sleep(self.delay_s)
        self.rendered.append(index)
        return RenderedPage(index, zoom_key, 20, 28, b"\xc0" * (20 * 28 * 3))


def make(qtbot: QtBot, scanned: list[int] | None = None, engine: _Engine | None = None) -> WordOptionsDialog:
    dialog = WordOptionsDialog(
        TOTAL,
        SCANNED if scanned is None else scanned,
        engine=engine,  # type: ignore[arg-type]
        source=Path("d.pdf") if engine is not None else None,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def picker_of(dialog: WordOptionsDialog) -> ScannedPagesPicker:
    assert dialog.picker is not None
    return dialog.picker


def visible_items(picker: ScannedPagesPicker) -> list[int]:
    return [
        int(picker.list.item(row).data(Qt.ItemDataRole.UserRole))
        for row in range(picker.list.count())
        if not picker.list.item(row).isHidden()
    ]


# --- Sin páginas escaneadas ---------------------------------------------------------------------


def test_without_scanned_pages_there_is_no_selector_and_no_ocr_radios(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[])
    assert dialog.picker is None and dialog.ocr_radio is None and dialog.keep_radio is None
    assert dialog.choice() == WordChoice(OcrMode.AUTO, None, frozenset())
    texts = [w.text() for w in dialog.findChildren(QWidget) if hasattr(w, "text")]
    assert strings_es.WordDialog.ADVANCED in texts
    assert "Sin OCR" not in texts  # el radio «Sin OCR» ya no existe
    assert not dialog.findChildren(QRadioButton)


def test_advanced_options_are_collapsed_and_hold_force_ocr(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[])
    assert not dialog.advanced_box.isVisible()
    assert dialog.force_check.text() == "Forzar OCR en todas las páginas"
    dialog.advanced_toggle.click()
    assert dialog.advanced_box.isVisible()
    dialog.force_check.setChecked(True)
    assert dialog.choice() == WordChoice(OcrMode.FORCE_OCR, None, frozenset())
    dialog.advanced_toggle.click()
    assert not dialog.advanced_box.isVisible()


def test_range_text_is_returned_and_empty_means_everything(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[])
    assert dialog.choice().range_text is None
    dialog.range_edit.setText(" 1-3 ")
    assert dialog.choice().range_text == "1-3"


# --- Con páginas escaneadas -----------------------------------------------------------------------


def test_with_scanned_pages_ocr_is_default_and_selector_lists_only_scanned_pages(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    assert dialog.ocr_radio is not None and dialog.keep_radio is not None
    assert dialog.ocr_radio.text() == "Convertir a texto editable (OCR)"
    assert dialog.keep_radio.text() == "Mantener todas las páginas escaneadas como imagen"
    assert dialog.ocr_radio.isChecked()
    picker = picker_of(dialog)
    assert picker.isVisible()
    assert visible_items(picker) == SCANNED  # ninguna página nativa aparece
    assert picker.list.count() == len(SCANNED)
    assert all(
        picker.list.item(row).checkState() == Qt.CheckState.Checked for row in range(picker.list.count())
    )
    assert picker.count_label.text() == "5 de 5 se convertirán a texto"
    assert dialog.choice() == WordChoice(OcrMode.AUTO, None, frozenset())  # nada que conservar


def test_unchecking_pages_keeps_them_as_images_and_updates_the_counter(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    picker._items[2].setCheckState(Qt.CheckState.Unchecked)
    picker._items[8].setCheckState(Qt.CheckState.Unchecked)
    assert picker.count_label.text() == "3 de 5 se convertirán a texto"
    assert picker.keep_as_image() == frozenset({2, 8})
    assert dialog.choice() == WordChoice(OcrMode.AUTO, None, frozenset({2, 8}))


def test_mark_all_and_unmark_all_buttons(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    assert picker.mark_all_button.text() == "Marcar todas"
    assert picker.unmark_all_button.text() == "Desmarcar todas"
    picker.unmark_all_button.click()
    assert picker.keep_as_image() == frozenset(SCANNED)
    assert picker.count_label.text() == "0 de 5 se convertirán a texto"
    picker.mark_all_button.click()
    assert picker.keep_as_image() == frozenset()
    assert picker.count_label.text() == "5 de 5 se convertirán a texto"


def test_clicking_a_thumbnail_toggles_its_checkbox(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    item = picker._items[5]
    qtbot.mouseClick(
        picker.list.viewport(), Qt.MouseButton.LeftButton, pos=picker.list.visualItemRect(item).center()
    )
    assert item.checkState() == Qt.CheckState.Unchecked
    qtbot.mouseClick(
        picker.list.viewport(), Qt.MouseButton.LeftButton, pos=picker.list.visualItemRect(item).center()
    )
    assert item.checkState() == Qt.CheckState.Checked


def test_keep_all_as_image_hides_the_selector_and_keeps_every_scanned_page(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    assert dialog.keep_radio is not None
    dialog.keep_radio.click()
    assert not picker_of(dialog).isVisible()
    assert dialog.choice() == WordChoice(OcrMode.AUTO, None, frozenset(SCANNED))  # sin DISABLED
    assert dialog.ocr_radio is not None
    dialog.ocr_radio.click()
    assert picker_of(dialog).isVisible()
    assert dialog.choice().keep_as_image == frozenset()


def test_keep_all_respects_the_range(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    assert dialog.keep_radio is not None
    dialog.keep_radio.click()
    dialog.range_edit.setText("1-3")  # páginas 1 a 3 = índices 0, 1 y 2
    assert dialog.choice().keep_as_image == frozenset({1, 2})


def test_force_ocr_disables_the_selector_and_ignores_unchecked_pages(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    picker._items[2].setCheckState(Qt.CheckState.Unchecked)
    dialog.advanced_toggle.click()
    dialog.force_check.setChecked(True)
    assert not picker.isEnabled()
    assert dialog.ocr_radio is not None and not dialog.ocr_radio.isEnabled()
    assert dialog.keep_radio is not None and not dialog.keep_radio.isEnabled()
    assert dialog.choice() == WordChoice(OcrMode.FORCE_OCR, None, frozenset())
    dialog.force_check.setChecked(False)
    assert picker.isEnabled() and dialog.ocr_radio.isEnabled()
    assert dialog.choice().keep_as_image == frozenset({2})  # la marca se conservó


def test_selector_shows_only_scanned_pages_of_the_range(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    dialog.range_edit.setText("1-3")
    assert visible_items(picker_of(dialog)) == [1, 2]
    assert picker_of(dialog).count_label.text() == "2 de 2 se convertirán a texto"
    dialog.range_edit.setText("4")  # solo la página nativa 4 (índice 3)
    assert visible_items(picker_of(dialog)) == []
    assert picker_of(dialog).empty_label.isVisible()
    assert dialog.choice().keep_as_image == frozenset()
    dialog.range_edit.clear()
    assert visible_items(picker_of(dialog)) == SCANNED
    assert not picker_of(dialog).empty_label.isVisible()


def test_unchecked_pages_survive_range_changes(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    picker._items[2].setCheckState(Qt.CheckState.Unchecked)  # p. ej. una cédula
    picker._items[8].setCheckState(Qt.CheckState.Unchecked)
    dialog.range_edit.setText("1-4")  # índices 0-3: solo siguen la 1 y la 2
    assert visible_items(picker) == [1, 2]
    assert dialog.choice().keep_as_image == frozenset({2})  # la 8 quedó fuera del rango
    dialog.range_edit.setText("2-10")  # índices 1-9: vuelven la 5, la 8 y la 9
    assert visible_items(picker) == [1, 2, 5, 8, 9]
    assert dialog.choice().keep_as_image == frozenset({2, 8})  # las marcas se conservaron
    dialog.range_edit.clear()
    assert dialog.choice().keep_as_image == frozenset({2, 8})


def test_marking_all_only_affects_the_visible_range(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    picker.unmark_all_button.click()
    dialog.range_edit.setText("1-3")
    picker.mark_all_button.click()
    assert dialog.choice().keep_as_image == frozenset()  # las de dentro del rango, marcadas
    dialog.range_edit.clear()
    assert picker.keep_as_image() == frozenset({5, 8, 9})  # las de fuera siguen sin marca


def test_half_typed_or_invalid_range_keeps_the_previous_list(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    dialog.range_edit.setText("1-3")
    dialog.range_edit.setText("1-")
    assert visible_items(picker_of(dialog)) == [1, 2]
    dialog.range_edit.setText("99")
    assert visible_items(picker_of(dialog)) == [1, 2]


def test_accept_rejects_an_invalid_range_and_accepts_a_valid_one(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    dialog.range_edit.setText("99")
    dialog.accept()
    assert dialog.result() == 0 and dialog.error_label.text() != ""
    dialog.range_edit.setText("1-3")
    dialog.accept()
    assert dialog.result() == 1 and dialog.error_label.text() == ""


def test_single_scanned_page_uses_singular_text(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[4])
    assert dialog.picker is not None
    assert strings_es.WordDialog.SCANNED_INTRO_ONE in [
        label.text() for label in dialog.findChildren(type(dialog.error_label))
    ]


# --- Documentos largos y miniaturas ---------------------------------------------------------------------


def test_long_document_keeps_every_scanned_page_selectable(qtbot: QtBot) -> None:
    pages = list(range(0, 1000, 2))  # 500 páginas escaneadas
    engine = _Engine(pages=1000)
    dialog = WordOptionsDialog(1000, pages, engine=engine, source=Path("d.pdf"))  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.show()
    picker = picker_of(dialog)
    assert picker.list.count() == 500
    assert len(visible_items(picker)) == 500  # ningún límite de renderizado oculta casillas
    picker.unmark_all_button.click()
    assert len(dialog.choice().keep_as_image) == 500
    picker._items[998].setCheckState(Qt.CheckState.Checked)
    assert len(dialog.choice().keep_as_image) == 499
    assert picker.wait_for_thumbnails()
    assert picker.loaded_thumbnails() == 500
    assert engine.handles and all(handle.closed for handle in engine.handles)
    assert engine.threads and threading.main_thread().name not in engine.threads


def test_placeholders_are_shown_before_thumbnails_arrive(qtbot: QtBot) -> None:
    dialog = make(qtbot)  # sin motor: nunca llegan miniaturas
    picker = picker_of(dialog)
    assert picker.loaded_thumbnails() == 0
    assert all(not picker.list.item(row).icon().isNull() for row in range(picker.list.count()))


def test_thumbnails_are_loaded_in_the_background_and_cached(qtbot: QtBot) -> None:
    engine = _Engine()
    dialog = make(qtbot, engine=engine)
    picker = picker_of(dialog)
    assert picker.wait_for_thumbnails()
    assert picker.loaded_thumbnails() == len(SCANNED)
    assert sorted(engine.rendered) == SCANNED
    picker.start_rendering()  # nada nuevo que pedir
    picker.wait_for_thumbnails()
    assert sorted(engine.rendered) == SCANNED


def test_closing_the_dialog_cancels_background_rendering(qtbot: QtBot) -> None:
    pages = list(range(300))
    engine = _Engine(pages=300, delay_s=0.01)
    dialog = WordOptionsDialog(300, pages, engine=engine, source=Path("d.pdf"))  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: len(engine.rendered) >= 3, timeout=3000)
    started = time.monotonic()
    dialog.reject()
    assert time.monotonic() - started < 2.0  # no espera a las 300 páginas (≈ 3 s)
    done = len(engine.rendered)
    assert done < 300
    assert engine.handles and all(handle.closed for handle in engine.handles)
    time.sleep(0.1)
    assert len(engine.rendered) == done  # el hilo ya terminó


def test_changing_the_range_renders_only_what_is_missing(qtbot: QtBot) -> None:
    engine = _Engine()
    dialog = make(qtbot, engine=engine)
    picker = picker_of(dialog)
    qtbot.wait(300)  # el selector general también pide sus miniaturas, una sola vez
    assert picker.wait_for_thumbnails() and dialog.page_picker.wait_for_thumbnails()
    before = len(engine.rendered)
    dialog.range_edit.setText("1-3")
    qtbot.wait(300)
    picker.wait_for_thumbnails()
    assert len(engine.rendered) == before  # las miniaturas ya estaban en caché


@pytest.mark.parametrize("scanned", [[], [0], [0, 1, 2]])
def test_dialog_builds_for_any_number_of_scanned_pages(qtbot: QtBot, scanned: list[int]) -> None:
    dialog = make(qtbot, scanned=scanned)
    assert (dialog.picker is not None) == bool(scanned)


def _red_page(page: int, width: int, height: int) -> RenderedPage:
    return RenderedPage(page, 1, width, height, b"\xff\x00\x00" * (width * height))


def test_vertical_and_horizontal_thumbnails_are_centered_in_the_same_box(qtbot: QtBot) -> None:
    dialog = make(qtbot)  # sin motor: las miniaturas se entregan a mano
    picker = picker_of(dialog)
    picker._show(1, _red_page(1, 96, 136), picker._cancel)  # vertical
    picker._show(2, _red_page(2, 136, 96), picker._cancel)  # horizontal (captura de pantalla)
    picker._show(5, _red_page(5, 300, 100), picker._cancel)  # muy apaisada
    centers = {}
    for page in (1, 2, 5):
        icon = picker._items[page].icon()
        assert icon.actualSize(picker.list.iconSize()) == QSize(THUMB_WIDTH, THUMB_HEIGHT)
        image = icon.pixmap(picker.list.iconSize()).toImage()
        rows = [
            y
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 60
        ]
        centers[page] = (min(rows) + max(rows)) / 2
    assert all(abs(center - THUMB_HEIGHT / 2) <= 1.5 for center in centers.values())
    assert max(centers.values()) - min(centers.values()) <= 1.5  # todas en la misma línea central