"""Diálogo de sugerencias: categoría, mensaje con contador, "Enviar" (correo o GitHub) y "Copiar"."""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QTimer
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.ports.feedback import DeliveryStatus
from application.use_cases.send_feedback import CopyFeedback, FeedbackRequest, SendFeedback
from domain.errors import FolioError, UnexpectedError
from domain.feedback import MAX_FEEDBACK_CHARS, FeedbackCategory, sanitize_text
from ui import strings_es

Scheduler = Callable[[int, Callable[[], None]], None]
"""``schedule(ms, callback)``: ejecuta ``callback`` pasados ``ms`` milisegundos."""

_CATEGORY_LABELS: Final = (
    (FeedbackCategory.IDEA, strings_es.Feedback.CATEGORY_IDEA),
    (FeedbackCategory.PROBLEM, strings_es.Feedback.CATEGORY_PROBLEM),
    (FeedbackCategory.IMPROVEMENT, strings_es.Feedback.CATEGORY_IMPROVEMENT),
)


def _qt_schedule(milliseconds: int, callback: Callable[[], None]) -> None:
    QTimer.singleShot(milliseconds, callback)


class FeedbackDialog(QDialog):
    """Accede a las sugerencias solo a través de ``SendFeedback`` y ``CopyFeedback``.

    - Texto vacío tras sanitizar: envío y copia deshabilitados y aviso "Escribe un mensaje".
    - Más de 2000 caracteres: el contador muestra los que sobran, el texto no se recorta y
      el envío queda deshabilitado (la copia también, porque el mensaje no sería válido).
    - ``URL_TOO_LONG``: no se abre el correo y se resalta "Copiar mensaje" (no copia sola).
    - Sin correo del desarrollador válido: el botón abre la página de GitHub Issues (sin precargar el
      mensaje) y el diálogo recuerda usar "Copiar mensaje"; solo se deshabilita si GitHub falla.
    - Copia correcta: confirmación visible 3 s con un temporizador inyectable.
    """

    def __init__(
        self,
        send: SendFeedback,
        copy: CopyFeedback,
        app_version: str,
        *,
        mail_configured: bool,
        github_issues: bool = False,
        catalog: MessageCatalog | None = None,
        schedule: Scheduler | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.Feedback
        self._send = send
        self._copy = copy
        self._version = app_version
        self._mail_configured = mail_configured
        self._github_issues = github_issues and not mail_configured
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._schedule = schedule if schedule is not None else _qt_schedule
        self._copied_token = 0
        self.delivery_status: DeliveryStatus | None = None
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumWidth(420)

        self.category_radios: dict[FeedbackCategory, QRadioButton] = {}
        categories = QHBoxLayout()
        categories.addWidget(QLabel(text.CATEGORY_LABEL))
        for category, label in _CATEGORY_LABELS:
            radio = QRadioButton(label)
            radio.setChecked(category is FeedbackCategory.IDEA)
            self.category_radios[category] = radio
            categories.addWidget(radio)
        categories.addStretch(1)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText(text.MESSAGE_PLACEHOLDER)
        self.text_edit.setAccessibleName(text.TITLE)
        self.counter_label = QLabel()
        self.counter_label.setObjectName("hintText")
        self.hint_label = QLabel()
        self.hint_label.setObjectName("errorText")
        self.hint_label.setWordWrap(True)
        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        self.copied_label = QLabel(text.COPIED)
        self.copied_label.setObjectName("confirmationTitle")
        self.copied_label.setVisible(False)
        privacy = QLabel(text.PRIVACY_NOTE_GITHUB if self._github_issues else text.PRIVACY_NOTE)
        privacy.setObjectName("hintText")
        privacy.setWordWrap(True)

        send_text = text.SEND_BY_GITHUB if self._github_issues else text.SEND_BY_MAIL
        self.send_button = QPushButton(send_text.label)
        self.send_button.setToolTip(send_text.tooltip)
        self.send_button.setObjectName("primaryButton")
        self.copy_button = QPushButton(text.COPY.label)
        self.copy_button.setToolTip(text.COPY.tooltip)
        self.close_button = QPushButton(strings_es.Dialogs.CLOSE)
        buttons = QHBoxLayout()
        buttons.addWidget(self.send_button)
        buttons.addWidget(self.copy_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.addLayout(categories)
        layout.addWidget(self.text_edit)
        layout.addWidget(self.counter_label)
        layout.addWidget(self.hint_label)
        layout.addWidget(self.message_label)
        layout.addWidget(self.copied_label)
        layout.addWidget(privacy)
        layout.addLayout(buttons)

        self.text_edit.textChanged.connect(self._on_text_changed)
        self.send_button.clicked.connect(self._on_send)
        self.copy_button.clicked.connect(self._on_copy)
        self.close_button.clicked.connect(self.reject)
        self._refresh()

    # -- estado visible -----------------------------------------------------------------------

    def category(self) -> FeedbackCategory:
        for category, radio in self.category_radios.items():
            if radio.isChecked():
                return category
        return FeedbackCategory.IDEA

    def sanitized_text(self) -> str:
        return sanitize_text(self.text_edit.toPlainText())

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.text_edit.setFocus()  # el foco inicial va al campo de texto (req. 17.1)

    def _refresh(self) -> None:
        text = strings_es.Feedback
        used = len(self.sanitized_text())
        excess = used - MAX_FEEDBACK_CHARS
        empty = used == 0
        too_long = excess > 0
        self.counter_label.setText(
            text.COUNTER_EXCESS.format(excess=excess)
            if too_long
            else text.COUNTER.format(used=used, max=MAX_FEEDBACK_CHARS)
        )
        valid = not empty and not too_long
        self.send_button.setEnabled(valid and self._can_send)
        self.copy_button.setEnabled(valid)
        self.hint_label.setText(text.EMPTY_HINT if empty else "")
        if not self.message_label.text():
            if self._github_issues:
                self.message_label.setText(text.GITHUB_HINT)
            elif not self._mail_configured:
                self.message_label.setText(text.NOT_CONFIGURED)

    @property
    def _can_send(self) -> bool:
        return self._mail_configured or self._github_issues

    def _on_text_changed(self) -> None:
        self._set_copy_highlight(False)
        self.copied_label.setVisible(False)
        self._refresh()

    def _set_copy_highlight(self, highlighted: bool) -> None:
        self.copy_button.setObjectName("highlightedButton" if highlighted else "")
        style = self.copy_button.style()
        if style is not None:
            style.unpolish(self.copy_button)
            style.polish(self.copy_button)

    def _request(self) -> FeedbackRequest:
        return FeedbackRequest(
            category=self.category(), text=self.text_edit.toPlainText(), app_version=self._version
        )

    # -- acciones --------------------------------------------------------------------------------

    def _on_send(self) -> None:
        self.copied_label.setVisible(False)
        try:
            result = self._send.execute(self._request())
        except FolioError as error:
            self.message_label.setText(self._catalog.message_for(error))
            return
        except Exception:
            self.message_label.setText(self._catalog.message_for(UnexpectedError()))
            return
        status = result.status
        self.delivery_status = status
        if status is DeliveryStatus.OPENED:
            self.message_label.clear()
            self.accept()
            return
        # El texto se conserva siempre; solo se explica qué ocurrió y qué hacer.
        self.message_label.setText(self._catalog.delivery_message(status))
        if status is DeliveryStatus.NOT_CONFIGURED:
            self._mail_configured = False
            self._github_issues = False
            self._refresh()
        if status in (
            DeliveryStatus.URL_TOO_LONG,
            DeliveryStatus.NO_MAIL_CLIENT,
            DeliveryStatus.NO_BROWSER,
        ):
            self._set_copy_highlight(True)

    def _on_copy(self) -> None:
        try:
            self._copy.execute(self._request())
        except FolioError as error:
            self.message_label.setText(self._catalog.message_for(error))
            return
        except Exception:
            self.message_label.setText(self._catalog.message_for(UnexpectedError()))
            return
        self.message_label.clear()
        self._set_copy_highlight(False)
        self.copied_label.setVisible(True)
        self._copied_token += 1
        token = self._copied_token
        self._schedule(strings_es.Feedback.COPIED_VISIBLE_MS, lambda: self._hide_copied(token))

    def _hide_copied(self, token: int) -> None:
        if token == self._copied_token:  # una copia más reciente reinicia el plazo
            self.copied_label.setVisible(False)
