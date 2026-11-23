"""Entrega de sugerencias por ``mailto:`` con el cliente de correo predeterminado.

Solo envía la categoría y la versión (en el asunto) y el texto que escribió la persona (en el
cuerpo). Nunca lee, adjunta ni menciona archivos. El correo del desarrollador se lee de la
configuración inyectada; no existe en el código fuente.
"""
from __future__ import annotations

from application.ports.feedback import DeliveryResult, DeliveryStatus
from application.ports.system import UrlOpenerPort
from domain.config import AppConfig
from domain.feedback import FeedbackMessage, is_valid_email
from domain.mailto import build_feedback_subject, build_mailto_url, is_url_too_long


class MailtoFeedbackAdapter:
    """Implementa ``FeedbackPort``."""

    def __init__(self, config: AppConfig, opener: UrlOpenerPort) -> None:
        self._config = config
        self._opener = opener

    def build_url(self, message: FeedbackMessage, app_version: str) -> str | None:
        """URL ``mailto:`` del mensaje, o ``None`` si no hay un correo válido configurado."""
        to = self._config.developer_email.strip()
        if not is_valid_email(to):
            return None
        subject = build_feedback_subject(message.category, app_version)
        return build_mailto_url(to, subject, message.text, self._config.subject_max_chars)

    def deliver(self, message: FeedbackMessage, app_version: str) -> DeliveryResult:
        url = self.build_url(message, app_version)
        if url is None:
            return DeliveryResult(DeliveryStatus.NOT_CONFIGURED)
        if is_url_too_long(url, self._config.mailto_max_url_length):
            return DeliveryResult(DeliveryStatus.URL_TOO_LONG)
        try:
            opened = self._opener.open_url(url)
        except OSError:
            opened = False
        if not opened:
            return DeliveryResult(DeliveryStatus.NO_MAIL_CLIENT)
        return DeliveryResult(DeliveryStatus.OPENED)
