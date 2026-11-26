"""Entrega de sugerencias abriendo la página de GitHub Issues del proyecto.

No envía nada: no añade el mensaje, la categoría ni la versión a la URL (privacidad). La persona
usa «Copiar mensaje» y lo pega en la página. La URL es una constante y se valida (``https`` y
host ``github.com``) antes de abrirla.
"""
from __future__ import annotations

from application.ports.feedback import DeliveryResult, DeliveryStatus
from application.ports.system import UrlOpenerPort
from domain.feedback import FeedbackMessage
from domain.project_links import ISSUES_NEW_URL, is_allowed_github_url


class GithubIssuesFeedbackAdapter:
    """Implementa ``FeedbackPort``."""

    def __init__(self, opener: UrlOpenerPort, url: str = ISSUES_NEW_URL) -> None:
        self._opener = opener
        self._url = url

    def deliver(self, message: FeedbackMessage, app_version: str) -> DeliveryResult:
        if not is_allowed_github_url(self._url):
            return DeliveryResult(DeliveryStatus.NOT_CONFIGURED)
        try:
            opened = self._opener.open_url(self._url)
        except OSError:
            opened = False
        if not opened:
            return DeliveryResult(DeliveryStatus.NO_BROWSER)
        return DeliveryResult(DeliveryStatus.OPENED)
