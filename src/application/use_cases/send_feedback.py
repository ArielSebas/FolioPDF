"""Entrega y copia de sugerencias. Solo se usa el texto que escribió la persona."""
from __future__ import annotations

from dataclasses import dataclass

from application.ports.feedback import DeliveryResult, FeedbackPort
from application.ports.system import ClipboardPort
from application.use_cases.common import controlled_errors
from domain.errors import ClipboardError
from domain.feedback import FeedbackMessage
from domain.mailto import build_feedback_subject


@dataclass(frozen=True)
class FeedbackRequest:
    """``category`` y ``text`` se validan en el dominio (por eso son ``object``)."""

    category: object
    text: object
    app_version: str


def _validated(request: FeedbackRequest) -> FeedbackMessage:
    return FeedbackMessage(category=request.category, text=request.text)


class SendFeedback:
    """Valida el mensaje y lo entrega por ``FeedbackPort`` (nunca lee ni adjunta archivos).

    El estado devuelto (``URL_TOO_LONG``, ``NO_MAIL_CLIENT``, ``NOT_CONFIGURED``...) no es un
    error: la interfaz lo traduce con ``MessageCatalog.delivery_message``.
    """

    def __init__(self, port: FeedbackPort) -> None:
        self._port = port

    def execute(self, request: FeedbackRequest) -> DeliveryResult:
        message = _validated(request)
        with controlled_errors():
            return self._port.deliver(message, request.app_version)


class CopyFeedback:
    """Copia al portapapeles categoría, texto y versión. Si falla, lanza ``ClipboardError``."""

    def __init__(self, clipboard: ClipboardPort) -> None:
        self._clipboard = clipboard

    def execute(self, request: FeedbackRequest) -> str:
        message = _validated(request)
        header = build_feedback_subject(message.category, request.app_version)
        full_text = f"{header}\n\n{message.text}"
        try:
            self._clipboard.set_text(full_text)
        except Exception as error:
            raise ClipboardError() from error
        return full_text