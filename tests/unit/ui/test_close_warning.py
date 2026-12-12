"""Aviso al cerrar con trabajo pendiente: operación en curso, cola de «Unir» o giros sin guardar."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMessageBox, QPushButton
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.common import OperationResult
from application.use_cases.merge_pdfs import MergeRequest
from ui import strings_es
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.qt_dialogs import QtDialogs
from ui.workers.qt_operation_runner import QtOperationRunner

TEXT = strings_es.CloseWarning
DOC = Path("C:/docs/informe.pdf")
A = Path("C:/docs/a.pdf")
B = Path("C:/docs/b.pdf")
C = Path("C:/docs/c.pdf")


class _Actions:
    """Acciones de la ventana: solo interesa saber si se llamó a ``shutdown``."""

    def __init__(self) -> None:
        self.shutdowns = 0

    def shutdown(self) -> bool:
        self.shutdowns += 1
        return True

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


class _Confirmer:
    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.calls: list[tuple[str, str]] = []

    def __call__(self, title: str, message: str) -> bool:
        self.calls.append((title, message))
        return self.answer


class Env:
    def __init__(self, qtbot: QtBot, answer: bool = False, *, document: bool = False) -> None:
        self.forgotten: list[Path | None] = []
        self.window = MainWindow(
            validate_pdf=lambda path: PdfInfo(5, False, False, True),
            forget_password=self.forgotten.append,
        )
        qtbot.addWidget(self.window)
        self.actions = _Actions()
        self.window.bind_operations(self.actions)  # type: ignore[arg-type]
        self.confirmer = _Confirmer(answer)
        self.window.set_close_confirmer(self.confirmer)
        if document:
            assert self.window.open_pdf(DOC)
            self.forgotten.clear()

    def close(self) -> bool:
        """Envía un cierre y dice si se aceptó."""
        event = QCloseEvent()
        self.window.closeEvent(event)
        return event.isAccepted()

    def asked_message(self) -> str:
        assert self.confirmer.calls, "no se preguntó"
        title, message = self.confirmer.calls[-1]
        assert title == TEXT.TITLE
        return message


# -- sin trabajo pendiente ----------------------------------------------------------------------------


def test_closing_from_the_welcome_screen_never_asks(qtbot: QtBot) -> None:
    env = Env(qtbot)
    assert env.window.pending_work_reasons() == []
    assert env.close() is True
    assert env.confirmer.calls == [] and env.actions.shutdowns == 1


def test_closing_with_a_pdf_open_only_for_reading_never_asks(qtbot: QtBot) -> None:
    env = Env(qtbot, document=True)
    assert env.close() is True
    assert env.confirmer.calls == [] and env.actions.shutdowns == 1
    assert env.forgotten == [None]  # ninguna contraseña sobrevive al cierre


def test_without_a_confirmer_the_window_closes_without_asking(qtbot: QtBot) -> None:
    env = Env(qtbot)
    env.window.set_close_confirmer(None)
    env.window.merge_tab.add_files([A, B])
    assert env.window.pending_work_reasons() == [TEXT.REASON_MERGE]
    assert env.close() is True and env.actions.shutdowns == 1


# -- cola de «Unir» --------------------------------------------------------------------------------------


def test_keep_working_with_files_in_the_merge_queue_cancels_the_close(qtbot: QtBot) -> None:
    env = Env(qtbot, answer=False, document=True)
    env.window.merge_tab.add_files([A, B])
    assert env.close() is False
    assert env.asked_message() == TEXT.BODY_SINGLE.format(reason=TEXT.REASON_MERGE)
    assert env.actions.shutdowns == 0  # nada se apagó
    assert env.forgotten == []  # ni se olvidó la contraseña del documento
    assert env.window.merge_tab.files() == [A, B]


def test_exit_anyway_with_files_in_the_merge_queue_closes(qtbot: QtBot) -> None:
    env = Env(qtbot, answer=True)
    env.window.merge_tab.add_files([A])
    assert env.close() is True
    assert len(env.confirmer.calls) == 1 and env.actions.shutdowns == 1
    assert env.forgotten == [None]


def test_an_emptied_queue_or_a_finished_merge_stops_asking(qtbot: QtBot) -> None:
    env = Env(qtbot)
    tab = env.window.merge_tab
    tab.add_files([A, B])
    tab.clear()
    assert env.window.pending_work_reasons() == []
    tab.add_files([A, B])
    env.window.mark_merge_saved()
    assert env.window.pending_work_reasons() == []
    assert env.close() is True and env.confirmer.calls == []


def test_editing_pages_or_adding_a_file_after_saving_warns_again(qtbot: QtBot) -> None:
    env = Env(qtbot)
    tab = env.window.merge_tab
    tab.add_files([A, B])
    env.window.mark_merge_saved()
    tab.set_file_pages(0, (0,), 4)  # cambiar las páginas de una tarjeta
    assert env.window.pending_work_reasons() == [TEXT.REASON_MERGE]
    env.window.mark_merge_saved()
    tab.add_files([C])  # o añadir otro archivo
    assert env.window.pending_work_reasons() == [TEXT.REASON_MERGE]
    env.window.mark_merge_saved()
    tab.list_widget.move_to(0, 2)  # o reordenar
    assert env.window.pending_work_reasons() == [TEXT.REASON_MERGE]


def test_removing_cards_until_none_are_left_stops_asking(qtbot: QtBot) -> None:
    env = Env(qtbot)
    tab = env.window.merge_tab
    tab.add_files([A, B])
    tab.list_widget.setCurrentRow(0)
    tab.list_widget.item(0).setSelected(True)
    tab.remove_selected()
    assert env.window.pending_work_reasons() == [TEXT.REASON_MERGE]
    tab.list_widget.item(0).setSelected(True)
    tab.remove_selected()
    assert tab.files() == [] and env.window.pending_work_reasons() == []


def test_a_successful_merge_marks_the_queue_as_saved(qtbot: QtBot) -> None:
    env = Env(qtbot)
    tab = env.window.merge_tab
    tab.add_files([A, B])

    class _Merger:
        def execute(self, request: MergeRequest, progress: object, token: object) -> OperationResult:
            return OperationResult((request.destination,), (2,))

    dialogs = SimpleNamespace(
        save_file=lambda title, suggested, file_filter: Path("C:/out/unido.pdf"),
        message=lambda text: None,
        info=lambda text: None,
    )
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=env.window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    controller = OperationController(
        env.window, runner, SimpleNamespace(merge=_Merger()), SimpleNamespace(), feedback, dialogs  # type: ignore[arg-type]
    )
    assert env.window.pending_work_reasons() == [TEXT.REASON_MERGE]
    controller.merge(tab.files())
    qtbot.waitUntil(lambda: not controller.is_running and not env.window.pending_work_reasons(), timeout=5000)
    assert env.close() is True and env.confirmer.calls == []


def test_choosing_pages_through_the_controller_marks_the_queue_as_changed(qtbot: QtBot) -> None:
    env = Env(qtbot)
    tab = env.window.merge_tab
    tab.add_files([A, B])
    env.window.mark_merge_saved()
    dialogs = SimpleNamespace(
        merge_file_pages=lambda source, total, current=None: (True, (1,)),
        message=lambda text: None,
    )
    validator = SimpleNamespace(execute=lambda path: PdfInfo(4, False, False, True))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=env.window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    controller = OperationController(
        env.window, runner, SimpleNamespace(validate_input=validator), SimpleNamespace(), feedback, dialogs  # type: ignore[arg-type]
    )
    controller.choose_merge_pages(1)
    assert tab.page_selections() == [None, (1,)]
    assert env.window.pending_work_reasons() == [TEXT.REASON_MERGE]


# -- giros en vista previa ------------------------------------------------------------------------------


def test_a_rotation_preview_warns_and_discarding_it_stops_asking(qtbot: QtBot) -> None:
    env = Env(qtbot, answer=False, document=True)
    env.window._rotation_preview = ("", 90)  # giro solo en pantalla, sin guardar
    assert env.window.pending_work_reasons() == [TEXT.REASON_ROTATION]
    assert env.close() is False
    assert env.asked_message() == TEXT.BODY_SINGLE.format(reason=TEXT.REASON_ROTATION)
    assert env.window.rotation_preview_state == ("", 90)  # el giro sigue ahí
    env.window.discard_rotation_preview()
    assert env.window.pending_work_reasons() == []
    assert env.close() is True and len(env.confirmer.calls) == 1


# -- operación en curso -----------------------------------------------------------------------------------


def test_an_operation_in_progress_warns_and_keep_working_does_not_stop_it(qtbot: QtBot) -> None:
    env = Env(qtbot, answer=False, document=True)
    env.window.set_operation_running(True)
    assert env.window.pending_work_reasons() == [TEXT.REASON_OPERATION]
    assert env.close() is False
    assert env.asked_message() == TEXT.BODY_SINGLE.format(reason=TEXT.REASON_OPERATION)
    assert env.actions.shutdowns == 0  # la operación no se cancela
    assert env.window._operation_running is True
    env.window.set_operation_running(False)
    assert env.close() is True and env.actions.shutdowns == 1


def test_exit_anyway_with_an_operation_in_progress_runs_the_normal_shutdown(qtbot: QtBot) -> None:
    env = Env(qtbot, answer=True)
    env.window.set_operation_running(True)
    assert env.close() is True and env.actions.shutdowns == 1


# -- varios motivos ------------------------------------------------------------------------------------------


def test_every_active_reason_is_listed_in_order(qtbot: QtBot) -> None:
    env = Env(qtbot, answer=False, document=True)
    env.window.merge_tab.add_files([A, B])
    env.window._rotation_preview = ("", 90)
    env.window.set_operation_running(True)
    assert env.window.pending_work_reasons() == [
        TEXT.REASON_OPERATION,
        TEXT.REASON_ROTATION,
        TEXT.REASON_MERGE,
    ]
    assert env.close() is False
    message = env.asked_message()
    assert TEXT.REASON_MERGE in message and TEXT.REASON_ROTATION in message
    assert TEXT.REASON_OPERATION in message
    assert message == TEXT.BODY_MULTIPLE.format(
        reasons="\n".join(
            TEXT.BULLET.format(reason=reason)
            for reason in (TEXT.REASON_OPERATION, TEXT.REASON_ROTATION, TEXT.REASON_MERGE)
        )
    )


def test_merge_queue_and_rotation_appear_together(qtbot: QtBot) -> None:
    env = Env(qtbot, answer=False, document=True)
    env.window.merge_tab.add_files([A])
    env.window._rotation_preview = ("1", 180)
    assert env.close() is False
    message = env.asked_message()
    assert message.count("• ") == 2
    assert TEXT.REASON_MERGE in message and TEXT.REASON_ROTATION in message


# -- diálogo real ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("pressed", "expected"), [("exit", True), ("stay", False), ("escape", False)])
def test_the_qt_dialog_only_returns_true_for_exit_anyway(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, pressed: str, expected: bool
) -> None:
    parent = MainWindow()
    qtbot.addWidget(parent)
    seen: dict[str, object] = {}

    def fake_exec(box: QMessageBox) -> int:
        buttons = {button.text(): button for button in box.buttons()}
        seen["icon"] = box.icon()
        seen["texts"] = sorted(buttons)
        seen["default"] = box.defaultButton().text()
        escape = box.escapeButton()
        seen["escape"] = escape.text() if escape is not None else None
        target = {
            "exit": buttons[TEXT.EXIT_ANYWAY],
            "stay": buttons[TEXT.KEEP_WORKING],
            "escape": escape,
        }[pressed]
        assert isinstance(target, QPushButton)
        target.click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    assert QtDialogs(parent).confirm_close(TEXT.TITLE, "mensaje") is expected
    assert seen["icon"] == QMessageBox.Icon.Warning
    assert seen["texts"] == sorted([TEXT.EXIT_ANYWAY, TEXT.KEEP_WORKING])
    assert seen["default"] == TEXT.KEEP_WORKING and seen["escape"] == TEXT.KEEP_WORKING
