from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QPushButton
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from ui import strings_es
from ui.dialogs.missing_recent_dialog import (
    MissingChoice,
    MissingRecentDialog,
    MissingRecentOutcome,
)
from ui.styles.loader import apply_stylesheet

MISSING = Path("C:\\Docs\\informe.pdf")
FOUND = [Path("C:\\Nuevo\\informe.pdf"), Path("C:\\Descargas\\informe.pdf")]


def make(qtbot: QtBot, found: list[Path]) -> tuple[MissingRecentDialog, list[int]]:
    calls: list[int] = []

    def search(_token: CancellationToken) -> list[Path]:
        calls.append(1)
        return found

    dialog = MissingRecentDialog(MISSING, search)
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog, calls


def test_dialog_explains_and_offers_the_four_actions(qtbot: QtBot) -> None:
    dialog, calls = make(qtbot, FOUND)
    assert "«informe.pdf»" in dialog.message_label.text()
    assert dialog.search_button.text() == "Buscar en mis carpetas"
    assert dialog.locate_button.text() == "Ubicar manualmente…"
    assert dialog.remove_button.text() == "Quitar del historial"
    assert dialog.cancel_button.text() == "Cancelar"
    assert not dialog.results.isVisible() and not dialog.open_selected_button.isVisible()
    assert calls == []  # no busca hasta que se pide


def test_search_lists_matches_but_never_opens_without_confirmation(qtbot: QtBot) -> None:
    dialog, calls = make(qtbot, FOUND)
    dialog.search_button.click()
    assert dialog.wait_search()
    assert calls == [1]
    assert dialog.results.isVisible() and dialog.results.count() == 2
    assert [dialog.results.item(i).text() for i in range(2)] == [str(p) for p in FOUND]
    assert dialog.open_selected_button.isVisible() and dialog.open_selected_button.isEnabled()
    assert dialog.outcome.choice is MissingChoice.CANCEL  # nada se abre solo
    assert dialog.result() == 0
    dialog.results.setCurrentRow(1)
    dialog.open_selected_button.click()
    assert dialog.outcome.choice is MissingChoice.OPEN_FOUND
    assert dialog.outcome.path == FOUND[1]


def test_single_match_message(qtbot: QtBot) -> None:
    dialog, _calls = make(qtbot, FOUND[:1])
    dialog.search_button.click()
    dialog.wait_search()
    assert dialog.status_label.text() == strings_es.MissingRecent.FOUND_ONE


def test_no_matches_is_reported_in_the_same_dialog(qtbot: QtBot) -> None:
    dialog, _calls = make(qtbot, [])
    dialog.search_button.click()
    dialog.wait_search()
    assert dialog.status_label.text() == strings_es.MissingRecent.NOT_FOUND
    assert not dialog.results.isVisible() and not dialog.open_selected_button.isVisible()
    assert dialog.isVisible()
    assert dialog.locate_button.isEnabled() and dialog.remove_button.isEnabled()


def test_search_failure_is_reported_as_not_found(qtbot: QtBot) -> None:
    def boom(_token: CancellationToken) -> list[Path]:
        raise RuntimeError("fallo")

    dialog = MissingRecentDialog(MISSING, boom)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.search_button.click()
    dialog.wait_search()
    assert dialog.status_label.text() == strings_es.MissingRecent.NOT_FOUND


def test_locate_and_remove_report_their_choice(qtbot: QtBot) -> None:
    dialog, _calls = make(qtbot, FOUND)
    dialog.locate_button.click()
    assert dialog.outcome.choice is MissingChoice.LOCATE and dialog.outcome.path is None
    dialog, _calls = make(qtbot, FOUND)
    dialog.remove_button.click()
    assert dialog.outcome.choice is MissingChoice.REMOVE


def test_cancel_and_close_change_nothing(qtbot: QtBot) -> None:
    dialog, _calls = make(qtbot, FOUND)
    dialog.cancel_button.click()
    assert dialog.outcome.choice is MissingChoice.CANCEL
    dialog, _calls = make(qtbot, FOUND)
    dialog.close()
    assert dialog.outcome.choice is MissingChoice.CANCEL


def test_closing_during_a_search_cancels_it(qtbot: QtBot) -> None:
    started: list[CancellationToken] = []

    def slow(token: CancellationToken) -> list[Path]:
        started.append(token)
        deadline = time.monotonic() + 3
        while not token.is_cancelled() and time.monotonic() < deadline:
            time.sleep(0.01)
        return FOUND

    dialog = MissingRecentDialog(MISSING, slow)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.search_button.click()
    qtbot.waitUntil(lambda: bool(started), timeout=2000)
    begin = time.monotonic()
    dialog.reject()
    assert time.monotonic() - begin < 2
    assert started[0].is_cancelled()
    assert dialog.outcome.choice is MissingChoice.CANCEL
    assert not dialog.results.isVisible()


def test_tooltips_fit_the_limit() -> None:
    for tool in (*strings_es.MissingRecent.TOOLS, strings_es.Recent.CLEAR):
        assert 0 < len(tool.tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS

# -- botones sin recortes, doble clic y selector manual --------------------------------------


def visible_buttons(dialog: MissingRecentDialog) -> list[QPushButton]:
    return [
        button
        for button in (
            dialog.open_selected_button,
            dialog.search_button,
            dialog.locate_button,
            dialog.remove_button,
            dialog.cancel_button,
        )
        if button.isVisible()
    ]


def assert_no_clipped_buttons(dialog: MissingRecentDialog) -> None:
    buttons = visible_buttons(dialog)
    assert 1 <= len(buttons) <= 4
    for button in buttons:
        assert button.width() >= button.sizeHint().width(), button.text()
    right_edge = max(button.geometry().right() for button in buttons)
    assert right_edge <= dialog.width()


def test_buttons_are_never_clipped_in_any_state(qtbot: QtBot, qapp: QApplication) -> None:
    apply_stylesheet(qapp)  # con el tema real: el relleno del QSS ensancha los botones
    try:
        release = threading.Event()

        def gated(_token: CancellationToken) -> list[Path]:
            release.wait(3)
            return FOUND

        dialog = MissingRecentDialog(MISSING, gated)
        qtbot.addWidget(dialog)
        dialog.show()
        assert_no_clipped_buttons(dialog)  # inicial
        dialog.search_button.click()
        assert_no_clipped_buttons(dialog)  # buscando
        release.set()
        dialog.wait_search()
        assert_no_clipped_buttons(dialog)  # con resultados
        assert not dialog.search_button.isVisible()
        assert dialog.open_selected_button.isVisible() and dialog.open_selected_button.isDefault()
        assert len(visible_buttons(dialog)) == 4

        empty, _calls = make(qtbot, [])
        empty.search_button.click()
        empty.wait_search()
        assert_no_clipped_buttons(empty)  # sin resultados
        assert empty.search_button.isVisible() and not empty.search_button.isEnabled()
    finally:
        qapp.setStyleSheet("")


def test_search_button_hides_only_when_results_are_shown(qtbot: QtBot) -> None:
    dialog, _calls = make(qtbot, FOUND)
    assert dialog.search_button.isVisible()
    dialog.search_button.click()
    dialog.wait_search()
    assert not dialog.search_button.isVisible()
    assert dialog.open_selected_button.isVisible()


def test_double_click_on_a_result_confirms_it(qtbot: QtBot) -> None:
    dialog, _calls = make(qtbot, FOUND)
    dialog.search_button.click()
    dialog.wait_search()
    qtbot.wait(30)  # deja que la lista se acomode tras ajustar el diálogo
    view = dialog.results.viewport()
    rect = dialog.results.visualItemRect(dialog.results.item(1))
    qtbot.mouseClick(view, Qt.MouseButton.LeftButton, pos=rect.center())
    position = QPointF(rect.center())
    double_click = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        position,
        view.mapToGlobal(position),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(view, double_click)
    assert dialog.outcome.choice is MissingChoice.OPEN_FOUND
    assert dialog.outcome.path == FOUND[1]
    assert dialog.result() == 1


def test_long_result_paths_do_not_widen_the_dialog(qtbot: QtBot) -> None:
    folders = [f"carpeta_muy_larga_{n}" for n in range(12)]
    long_path = Path("C:\\", *folders, "informe.pdf")
    dialog, _calls = make(qtbot, [long_path])
    dialog.search_button.click()
    dialog.wait_search()
    assert dialog.width() < 900
    assert_no_clipped_buttons(dialog)


def make_with_locate(
    qtbot: QtBot, answers: list[Path | None]
) -> tuple[MissingRecentDialog, list[int]]:
    calls: list[int] = []

    def locate() -> Path | None:
        calls.append(1)
        return answers.pop(0)

    dialog = MissingRecentDialog(MISSING, lambda _token: FOUND, locate=locate)
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog, calls


def test_cancelling_the_manual_picker_keeps_the_dialog_exactly_as_it_was(qtbot: QtBot) -> None:
    dialog, calls = make_with_locate(qtbot, [None])
    dialog.search_button.click()
    dialog.wait_search()
    status = dialog.status_label.text()
    before = [button.isVisible() for button in visible_buttons(dialog)]
    dialog.locate_button.click()
    assert calls == [1]
    assert dialog.isVisible() and dialog.result() == 0
    assert dialog.outcome.choice is MissingChoice.CANCEL
    assert dialog.status_label.text() == status
    assert dialog.results.isVisible() and dialog.results.count() == 2
    assert [button.isVisible() for button in visible_buttons(dialog)] == before
    dialog.remove_button.click()  # se puede elegir otra acción después
    assert dialog.outcome.choice is MissingChoice.REMOVE
    assert dialog.result() == 1


def test_cancelled_picker_still_allows_searching_afterwards(qtbot: QtBot) -> None:
    dialog, _calls = make_with_locate(qtbot, [None])
    dialog.locate_button.click()
    assert dialog.isVisible() and dialog.search_button.isEnabled()
    dialog.search_button.click()
    dialog.wait_search()
    assert dialog.results.count() == 2


def test_chosen_file_closes_the_dialog_with_the_new_path(qtbot: QtBot) -> None:
    chosen = Path("C:\\Otro\\informe.pdf")
    dialog, calls = make_with_locate(qtbot, [None, chosen])
    dialog.locate_button.click()  # primero cancela
    assert dialog.isVisible()
    dialog.locate_button.click()  # luego elige
    assert calls == [1, 1]
    assert dialog.outcome == MissingRecentOutcome(MissingChoice.LOCATE, chosen)
    assert dialog.result() == 1
