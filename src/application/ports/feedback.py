"""Puerto de entrega de sugerencias."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from domain.feedback import FeedbackMessage


class DeliveryStatus(StrEnum):
    OPENED = "opened"
    URL_TOO_LONG = "url_too_long"
    NO_MAIL_CLIENT = "no_mail_client"
    NOT_CONFIGURED = "not_configured"
    NO_BROWSER = "no_browser"


@dataclass(frozen=True)
class DeliveryResult:
    status: DeliveryStatus


class FeedbackPort(Protocol):
    def deliver(self, message: FeedbackMessage, app_version: str) -> DeliveryResult: ...