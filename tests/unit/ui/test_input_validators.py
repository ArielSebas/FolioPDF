"""Los campos de número y de rango de páginas solo aceptan al teclear lo que puede ser válido."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit, QWidget
from pytestqt.qtbot import QtBot

from domain.errors import FolioError
from domain.page_range import parse_page_ranges
from ui.dialogs.image_export_dialog import ImageExportDialog
from ui.dialogs.range_dialog import RangeDialog
from ui.dialogs.word_options_dialog import WordOptionsDialog
from ui.ribbon.tab_split_organize import SplitOrganizeTab
from ui.validators import DIGITS_PATTERN, PAGE_RANGE_PATTERN
from ui.viewer.nav_bar import NavBar


_KEEP_ALIVE: list[QWidget] = []


def _typed(qtbot: QtBot, edit: QLineEdit, text: str) -> str:
    edit.clear()
    edit.setFocus()
    qtbot.keyClicks(edit, text)
    return edit.text()


def _range_edits(qtbot: QtBot) -> dict[str, QLineEdit]:
    """Los widgets se guardan en ``_KEEP_ALIVE`` para que Python no los destruya a mitad de prueba."""
    tab = SplitOrganizeTab()
    tab.set_document_open(True, 10)
    export = ImageExportDialog(10)
    word = WordOptionsDialog(10, [1, 2])
    dialog = RangeDialog(10)
    _KEEP_ALIVE[:] = [tab, export, word, dialog]
    for widget in _KEEP_ALIVE:
        qtbot.addWidget(widget)
        widget.show()
    return {
        "cinta": tab.range_edit,
        "imágenes": export.range_edit,
        "Word": word.range_edit,
        "rango": dialog.range_edit,
    }


def test_patterns_are_the_requested_ones() -> None:
    assert DIGITS_PATTERN == r"^[0-9]*$"
    assert PAGE_RANGE_PATTERN == r"^[0-9,\-\s]*$"


def test_page_number_field_accepts_only_digits(qtbot: QtBot) -> None:
    nav = NavBar()
    qtbot.addWidget(nav)
    nav.set_document_open(True)
    nav.set_page_state(1, 10)
    nav.show()
    assert _typed(qtbot, nav.page_edit, "1a2-b,.x3 ") == "123"
    assert _typed(qtbot, nav.page_edit, "abc") == ""


def test_page_number_still_validates_the_range_on_enter(qtbot: QtBot) -> None:
    nav = NavBar()
    qtbot.addWidget(nav)
    nav.set_document_open(True)
    nav.set_page_state(2, 10)
    nav.show()
    requested: list[int] = []
    nav.page_requested.connect(requested.append)
    _typed(qtbot, nav.page_edit, "7")
    qtbot.keyClick(nav.page_edit, Qt.Key.Key_Return)
    assert requested == [7]
    _typed(qtbot, nav.page_edit, "99")
    qtbot.keyClick(nav.page_edit, Qt.Key.Key_Return)
    assert requested == [7] and nav.message_label.isVisibleTo(nav)  # fuera de rango: mensaje


def test_every_range_field_blocks_letters_and_symbols(qtbot: QtBot) -> None:
    for name, edit in _range_edits(qtbot).items():
        assert edit.validator() is not None, name
        assert _typed(qtbot, edit, "1a-3,x 5;.#") == "1-3, 5", name


def test_every_range_field_allows_digits_commas_hyphens_and_spaces(qtbot: QtBot) -> None:
    for name, edit in _range_edits(qtbot).items():
        assert _typed(qtbot, edit, "1-3, 5,7 -9") == "1-3, 5,7 -9", name


@pytest.mark.parametrize("text", ["1--3", "1,,2", "-", "3-1", "99", "1-"])
def test_domain_still_rejects_malformed_or_out_of_range_text_the_field_lets_through(
    qtbot: QtBot, text: str
) -> None:
    for name, edit in _range_edits(qtbot).items():
        assert _typed(qtbot, edit, text) == text, name  # el validador solo filtra caracteres
    with pytest.raises(FolioError):
        parse_page_ranges(text, 10)


def test_range_dialog_still_explains_a_malformed_range(qtbot: QtBot) -> None:
    dialog = RangeDialog(10)
    qtbot.addWidget(dialog)
    dialog.show()
    _typed(qtbot, dialog.range_edit, "1--3")
    dialog.accept()
    assert dialog.error_label.text() and dialog.result() == 0
