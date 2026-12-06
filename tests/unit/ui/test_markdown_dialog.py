"""Diálogo de PDF a Markdown: rango, separadores de página y selector de páginas escaneadas."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from domain.ocr_selection import OcrMode
from ui import strings_es
from ui.dialogs.markdown_choice import MarkdownChoice
from ui.dialogs.markdown_options_dialog import MarkdownOptionsDialog
from ui.widgets.scanned_pages_picker import ScannedPagesPicker

from .test_word_options_dialog import SCANNED, TOTAL, _Engine, picker_of, visible_items


def make(
    qtbot: QtBot,
    scanned: list[int] | None = None,
    engine: _Engine | None = None,
    initial: tuple[int, ...] = (),
) -> MarkdownOptionsDialog:
    dialog = MarkdownOptionsDialog(
        TOTAL,
        SCANNED if scanned is None else scanned,
        engine=engine,  # type: ignore[arg-type]
        source=Path("d.pdf") if engine is not None else None,
        initial_pages=initial,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def uncheck(picker: ScannedPagesPicker, page: int) -> None:
    for row in range(picker.list.count()):
        item = picker.list.item(row)
        if int(item.data(Qt.ItemDataRole.UserRole)) == page:
            item.setCheckState(Qt.CheckState.Unchecked)
            return
    raise AssertionError(page)


# -- sin páginas escaneadas ---------------------------------------------------------------------


def test_without_scanned_pages_only_range_and_page_breaks_are_asked(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[])
    assert dialog.windowTitle() == strings_es.MarkdownDialog.TITLE == "PDF a Markdown"
    assert dialog.picker is None and dialog.ocr_radio is None and dialog.skip_radio is None
    assert dialog.choice() == MarkdownChoice(OcrMode.AUTO, None, frozenset(), False)
    assert dialog.page_breaks_check.text() == "Separar páginas con una línea (---)"
    assert not dialog.page_breaks_check.isChecked()
    assert dialog.page_breaks_check.toolTip() == strings_es.MarkdownDialog.PAGE_BREAKS.tooltip
    texts = [w.text() for w in dialog.findChildren(QWidget) if hasattr(w, "text")]
    assert strings_es.MarkdownDialog.ADVANCED in texts
    assert dialog.buttons.button(dialog.buttons.StandardButton.Ok).text() == "Convertir"


def test_page_breaks_checkbox_reaches_the_choice(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[])
    dialog.page_breaks_check.setChecked(True)
    assert dialog.include_page_breaks
    assert dialog.choice() == MarkdownChoice(OcrMode.AUTO, None, frozenset(), True)


def test_range_text_and_initial_pages(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[], initial=(0, 1, 2, 6))
    assert dialog.range_text() == "1-3, 7"
    dialog.range_edit.setText("2-4")
    assert dialog.choice().range_text == "2-4"
    dialog.range_edit.clear()
    assert dialog.choice().range_text is None


def test_the_page_picker_grows_and_follows_the_range_field(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[])
    layout = dialog.layout()
    assert layout is not None
    index = layout.indexOf(dialog.page_picker)
    assert layout.stretch(index) == 1 if hasattr(layout, "stretch") else True
    dialog.range_edit.setText("1-2")
    assert dialog.page_picker.selected_pages() == [0, 1]


# -- validación ---------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["9-30", "5-2", "0"])
def test_invalid_range_keeps_the_dialog_open_and_explains(qtbot: QtBot, text: str) -> None:
    dialog = make(qtbot, scanned=[])
    dialog.range_edit.setText(text)
    dialog.accept()
    assert dialog.result() == 0 and dialog.error_label.text() != ""
    dialog.range_edit.setText("1-3")
    dialog.accept()
    assert dialog.result() == 1 and dialog.error_label.text() == ""


# -- con páginas escaneadas ---------------------------------------------------------------------


def test_with_scanned_pages_ocr_is_the_default(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    assert dialog.ocr_radio is not None and dialog.ocr_radio.isChecked()
    assert dialog.skip_radio is not None and not dialog.skip_radio.isChecked()
    assert dialog.ocr_radio.text() == strings_es.MarkdownDialog.OPTION_OCR.label
    assert dialog.skip_radio.text() == strings_es.MarkdownDialog.OPTION_SKIP.label
    assert dialog.choice() == MarkdownChoice(OcrMode.AUTO, None, frozenset(), False)
    picker = picker_of(dialog)
    assert visible_items(picker) == SCANNED and picker.isVisible()


def test_the_scanned_notice_says_they_add_no_text_and_the_picker_uses_markdown_texts(
    qtbot: QtBot,
) -> None:
    dialog = make(qtbot)
    texts = [w.text() for w in dialog.findChildren(QWidget) if hasattr(w, "text")]
    assert strings_es.MarkdownDialog.SCANNED_INTRO.format(count=len(SCANNED)) in texts
    assert "no aportarán nada" in strings_es.MarkdownDialog.SCANNED_INTRO
    picker = picker_of(dialog)
    assert picker.hint_label.text() == strings_es.MarkdownDialog.PICKER_HINT
    assert "OCR" in picker.count_label.text() and "imagen" not in picker.count_label.text()
    single = make(qtbot, scanned=[3])
    texts = [w.text() for w in single.findChildren(QWidget) if hasattr(w, "text")]
    assert strings_es.MarkdownDialog.SCANNED_INTRO_ONE in texts


def test_unchecking_pages_skips_them_without_ocr(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    uncheck(picker, 2)
    uncheck(picker, 8)
    assert dialog.choice() == MarkdownChoice(OcrMode.AUTO, None, frozenset({2, 8}), False)


def test_choosing_to_skip_all_scanned_pages(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    assert dialog.skip_radio is not None
    dialog.skip_radio.setChecked(True)
    assert not picker_of(dialog).isVisible()
    assert dialog.choice().skip_ocr_pages == frozenset(SCANNED)
    assert dialog.choice().mode is OcrMode.AUTO


def test_picker_follows_the_typed_range_and_keeps_marks_of_hidden_pages(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    uncheck(picker, 8)
    dialog.range_edit.setText("1-3")
    assert visible_items(picker) == [1, 2]
    assert dialog.scanned_in_range() == [1, 2]
    assert dialog.choice().skip_ocr_pages == frozenset()  # la 9 está fuera del rango
    dialog.range_edit.setText("1-6")
    assert visible_items(picker) == [1, 2, 5]
    dialog.range_edit.setText("1-")  # a medio escribir: se conserva la lista
    assert visible_items(picker) == [1, 2, 5]
    dialog.range_edit.setText("8-10")
    assert visible_items(picker) == [8, 9]
    assert dialog.choice().skip_ocr_pages == frozenset({8})
    dialog.range_edit.setText("4")
    assert visible_items(picker) == [] and picker.empty_label.isVisible()


def test_skip_all_only_covers_scanned_pages_inside_the_range(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    dialog.range_edit.setText("1-6")
    assert dialog.skip_radio is not None
    dialog.skip_radio.setChecked(True)
    assert dialog.choice() == MarkdownChoice(OcrMode.AUTO, "1-6", frozenset({1, 2, 5}), False)


def test_force_ocr_disables_the_scanned_controls_and_skips_nothing(qtbot: QtBot) -> None:
    dialog = make(qtbot)
    picker = picker_of(dialog)
    uncheck(picker, 2)
    assert dialog.advanced_box.isHidden()
    dialog.advanced_toggle.setChecked(True)
    assert not dialog.advanced_box.isHidden()
    dialog.force_check.setChecked(True)
    assert dialog.force_ocr and not dialog.force_note.isHidden()
    assert dialog.ocr_radio is not None and dialog.skip_radio is not None
    assert not dialog.ocr_radio.isEnabled() and not dialog.skip_radio.isEnabled()
    assert not picker.isEnabled()
    assert dialog.choice() == MarkdownChoice(OcrMode.FORCE_OCR, None, frozenset(), False)
    dialog.force_check.setChecked(False)
    assert dialog.ocr_radio.isEnabled() and picker.isEnabled()
    assert dialog.choice().skip_ocr_pages == frozenset({2})


def test_force_ocr_without_scanned_pages_still_works(qtbot: QtBot) -> None:
    dialog = make(qtbot, scanned=[])
    dialog.force_check.setChecked(True)
    assert dialog.choice().mode is OcrMode.FORCE_OCR


# -- miniaturas ---------------------------------------------------------------------------------


def test_thumbnail_threads_stop_on_accept_and_on_close(qtbot: QtBot) -> None:
    engine = _Engine()
    dialog = make(qtbot, engine=engine)
    qtbot.waitUntil(lambda: bool(engine.handles), timeout=3000)
    dialog.accept()
    qtbot.waitUntil(lambda: all(h.closed for h in engine.handles), timeout=3000)
    other_engine = _Engine()
    other = make(qtbot, engine=other_engine)
    qtbot.waitUntil(lambda: bool(other_engine.handles), timeout=3000)
    other.reject()
    qtbot.waitUntil(lambda: all(h.closed for h in other_engine.handles), timeout=3000)


def test_dialog_fits_the_available_screen_height(qtbot: QtBot) -> None:
    from PySide6.QtGui import QGuiApplication

    dialog = make(qtbot)
    screen = QGuiApplication.primaryScreen()
    assert screen is not None
    assert dialog.height() <= screen.availableGeometry().height()
