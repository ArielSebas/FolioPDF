"""``FeedbackDialog``: modo correo (``mailto:``) y modo GitHub Issues sin correo configurado."""
from __future__ import annotations

from pytestqt.qtbot import QtBot

from application.ports.feedback import DeliveryResult, DeliveryStatus
from application.use_cases.send_feedback import CopyFeedback, SendFeedback
from domain.feedback import FeedbackMessage
from ui import strings_es
from ui.dialogs.feedback_dialog import FeedbackDialog


class Port:
    def __init__(self, status: DeliveryStatus = DeliveryStatus.OPENED) -> None:
        self.status = status
        self.calls = 0

    def deliver(self, message: FeedbackMessage, app_version: str) -> DeliveryResult:
        self.calls += 1
        return DeliveryResult(self.status)


class Clipboard:
    def set_text(self, text: str) -> None:
        self.text = text


def make(
    qtbot: QtBot, *, mail: bool, github: bool, status: DeliveryStatus = DeliveryStatus.OPENED
) -> tuple[FeedbackDialog, Port]:
    port = Port(status)
    dialog = FeedbackDialog(
        SendFeedback(port),
        CopyFeedback(Clipboard()),
        "0.1.0",
        mail_configured=mail,
        github_issues=github,
    )
    qtbot.addWidget(dialog)
    return dialog, port


def test_github_mode_enables_the_button_and_explains_copy_then_paste(qtbot: QtBot) -> None:
    dialog, port = make(qtbot, mail=False, github=True)
    assert dialog.send_button.text() == strings_es.Feedback.SEND_BY_GITHUB.label
    assert "Copiar mensaje" in dialog.message_label.text()
    assert "GitHub" in dialog.message_label.text()
    assert not dialog.send_button.isEnabled()  # sin texto
    dialog.text_edit.setPlainText("Una idea")
    assert dialog.send_button.isEnabled() and dialog.copy_button.isEnabled()
    dialog.send_button.click()
    assert port.calls == 1 and dialog.delivery_status is DeliveryStatus.OPENED


def test_github_mode_failure_keeps_the_text_and_highlights_copy(qtbot: QtBot) -> None:
    dialog, _port = make(qtbot, mail=False, github=True, status=DeliveryStatus.NO_BROWSER)
    dialog.text_edit.setPlainText("Una idea")
    dialog.send_button.click()
    assert dialog.text_edit.toPlainText() == "Una idea"
    assert "navegador" in dialog.message_label.text()
    assert dialog.copy_button.objectName() == "highlightedButton"


def test_mail_mode_keeps_the_mail_button(qtbot: QtBot) -> None:
    dialog, _port = make(qtbot, mail=True, github=False)
    assert dialog.send_button.text() == strings_es.Feedback.SEND_BY_MAIL.label
    dialog.text_edit.setPlainText("Una idea")
    assert dialog.send_button.isEnabled()


def test_without_mail_nor_github_the_send_button_stays_disabled(qtbot: QtBot) -> None:
    dialog, _port = make(qtbot, mail=False, github=False)
    dialog.text_edit.setPlainText("Una idea")
    assert not dialog.send_button.isEnabled()
    assert dialog.message_label.text() == strings_es.Feedback.NOT_CONFIGURED
