"""``GithubIssuesFeedbackAdapter``: abre la URL fija de Issues sin enviar el mensaje."""
from __future__ import annotations

import pytest

from application.ports.feedback import DeliveryStatus
from domain.feedback import FeedbackCategory, FeedbackMessage
from infrastructure.feedback.github_issues_adapter import GithubIssuesFeedbackAdapter

NEW_ISSUE_URL = "https://github.com/ArielSebas/FolioPDF/issues/new/choose"
SECRET = "texto privado de la persona"


class Opener:
    def __init__(self, result: bool = True, error: bool = False) -> None:
        self.urls: list[str] = []
        self._result = result
        self._error = error

    def open_url(self, url: str) -> bool:
        self.urls.append(url)
        if self._error:
            raise OSError("sin navegador")
        return self._result


def message() -> FeedbackMessage:
    return FeedbackMessage(category=FeedbackCategory.IDEA, text=SECRET)


def test_opens_the_fixed_issues_url_without_the_message() -> None:
    opener = Opener()
    result = GithubIssuesFeedbackAdapter(opener).deliver(message(), "0.1.0")
    assert result.status is DeliveryStatus.OPENED
    assert opener.urls == [NEW_ISSUE_URL]
    assert SECRET not in opener.urls[0] and "0.1.0" not in opener.urls[0]


@pytest.mark.parametrize("opener", [Opener(result=False), Opener(error=True)])
def test_reports_no_browser_when_it_cannot_open(opener: Opener) -> None:
    result = GithubIssuesFeedbackAdapter(opener).deliver(message(), "0.1.0")
    assert result.status is DeliveryStatus.NO_BROWSER


@pytest.mark.parametrize(
    "url",
    ["http://github.com/ArielSebas/FolioPDF/issues", "https://evil.example/issues", "mailto:a@b.co"],
)
def test_never_opens_a_url_that_is_not_https_github(url: str) -> None:
    opener = Opener()
    result = GithubIssuesFeedbackAdapter(opener, url).deliver(message(), "0.1.0")
    assert result.status is DeliveryStatus.NOT_CONFIGURED
    assert opener.urls == []
