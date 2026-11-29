"""«Cambiar PDF» en la esquina del Ribbon: visible con documento, en todas las pestañas."""
from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo
from ui import strings_es
from ui.main_window import MAX_MIN_WINDOW_WIDTH, MainWindow
from ui.ribbon.tab_home_view import HomeTab
from ui.ribbon.tool_button import RibbonToolButton

FIRST = Path("a.pdf")
SECOND = Path("b.pdf")


class _Picker:
    def __init__(self, answer: Path | None = SECOND) -> None:
        self.answer = answer
        self.calls = 0

    def __call__(self) -> Path | None:
        self.calls += 1
        return self.answer


def make(qtbot: QtBot, picker: _Picker | None = None, *, with_document: bool = True) -> MainWindow:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(5, False, False, True),
        pick_pdf=picker if picker is not None else _Picker(),
        show_message=lambda text: None,
    )
    qtbot.addWidget(window)
    window.resize(1000, 700)
    window.show()
    if with_document:
        assert window.open_pdf(FIRST)
    return window


def tabs(window: MainWindow) -> list[object]:
    return [
        window.home_tab,
        window.merge_tab,
        window.organize_tab,
        window.convert_tab,
        window.tools_tab,
    ]


def test_button_is_hidden_without_a_document_and_shown_with_one(qtbot: QtBot) -> None:
    window = make(qtbot, with_document=False)
    button = window.ribbon.change_pdf_button
    assert not button.isVisible()  # la bienvenida ya ofrece su botón «Abrir PDF»
    assert window.open_pdf(FIRST)
    assert button.isVisible()
    window.set_document_open(None)
    assert not button.isVisible()


def test_button_has_text_icon_and_shortcut_tooltip(qtbot: QtBot) -> None:
    window = make(qtbot)
    button = window.ribbon.change_pdf_button
    assert button.text() == "Cambiar PDF"
    assert not button.icon().isNull()
    assert button.toolTip() == "Abre otro PDF y reemplaza el actual (Ctrl+O)"
    assert button.isEnabled()


def test_home_tab_no_longer_has_its_own_open_button(qtbot: QtBot) -> None:
    window = make(qtbot)
    assert not hasattr(window.home_tab, "open_button")
    assert not hasattr(HomeTab, "open_requested")
    texts = [button.text() for button in window.home_tab.findChildren(RibbonToolButton)]
    assert "Abrir" not in texts and "Cambiar PDF" not in texts  # sin duplicados en Inicio / Ver


def test_button_is_visible_and_works_from_every_tab(qtbot: QtBot) -> None:
    picker = _Picker(SECOND)
    window = make(qtbot, picker)
    button = window.ribbon.change_pdf_button
    for number, tab in enumerate(tabs(window), start=1):
        window.ribbon.setCurrentWidget(tab)  # type: ignore[arg-type]
        assert button.isVisible()
        window.open_pdf(FIRST)  # vuelve al documento inicial
        picker.answer = Path(f"otro{number}.pdf")
        button.click()
        assert picker.calls == number
        assert window.document_path == Path(f"otro{number}.pdf")


def test_cancelling_the_picker_keeps_the_current_document(qtbot: QtBot) -> None:
    picker = _Picker(None)
    window = make(qtbot, picker)
    window.ribbon.change_pdf_button.click()
    assert picker.calls == 1 and window.document_path == FIRST


def test_button_is_blocked_during_an_operation_and_feedback_stays_active(qtbot: QtBot) -> None:
    window = make(qtbot)
    button = window.ribbon.change_pdf_button
    normal_tip = button.toolTip()
    window.set_operation_running(True)
    assert not button.isEnabled()
    assert button.toolTip() == strings_es.Ribbon.OPERATION_RUNNING_TOOLTIP
    assert window.ribbon.feedback_button.isEnabled()
    window.set_operation_running(False)
    assert button.isEnabled() and button.toolTip() == normal_tip


def test_ctrl_o_opens_the_picker_when_idle(qtbot: QtBot) -> None:
    picker = _Picker(SECOND)
    window = make(qtbot, picker)
    window.shortcut_open.activated.emit()
    assert picker.calls == 1 and window.document_path == SECOND


def test_ctrl_o_does_nothing_during_an_operation(qtbot: QtBot) -> None:
    picker = _Picker(SECOND)
    window = make(qtbot, picker)
    window.set_operation_running(True)
    window.shortcut_open.activated.emit()
    assert picker.calls == 0 and window.document_path == FIRST
    window.set_operation_running(False)
    window.shortcut_open.activated.emit()
    assert picker.calls == 1 and window.document_path == SECOND


def test_ctrl_o_works_without_a_document(qtbot: QtBot) -> None:
    picker = _Picker(SECOND)
    window = make(qtbot, picker, with_document=False)
    window.shortcut_open.activated.emit()
    assert picker.calls == 1 and window.document_path == SECOND


@pytest.mark.parametrize("index", range(4))
def test_minimum_width_still_shows_both_corner_buttons_unclipped(qtbot: QtBot, index: int) -> None:
    window = make(qtbot)
    window.resize(window.minimumSize())
    qtbot.wait(20)
    assert window.minimumWidth() <= MAX_MIN_WINDOW_WIDTH
    window.ribbon.setCurrentIndex(index)
    qtbot.wait(10)
    ribbon = window.ribbon
    change, feedback = ribbon.change_pdf_button, ribbon.feedback_button
    assert change.isVisible() and feedback.isVisible()
    assert change.width() >= change.minimumSizeHint().width()
    assert feedback.width() >= feedback.minimumSizeHint().width()
    assert change.mapTo(window, change.rect().topRight()).x() < feedback.mapTo(window, feedback.rect().topLeft()).x()
    assert feedback.mapTo(window, feedback.rect().topRight()).x() <= window.width()
    tab_bar_right = ribbon.tabBar().mapTo(window, ribbon.tabBar().rect().topRight()).x()
    assert tab_bar_right < change.mapTo(window, change.rect().topLeft()).x()  # no pisa las pestañas
