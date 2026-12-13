"""Flujo de PDF a Markdown en el controlador: análisis, diálogo, guardado y reintentos."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.progress import ProgressCallback
from application.use_cases.analyze_scanned_pages import ScanAnalysis, ScanAnalysisRequest
from application.use_cases.common import OperationResult, ResultNotice
from application.use_cases.convert_to_markdown import MarkdownRequest
from domain.errors import DestinationExistsError, OcrUnavailableError
from domain.markdown import MarkdownOptions
from domain.ocr_selection import OcrFallback, OcrMode, OperationKind
from ui import strings_es
from ui.dialogs.conflict_dialog import ConflictChoice
from ui.dialogs.markdown_choice import MarkdownChoice
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.workers.qt_operation_runner import QtOperationRunner

from .test_word_flow import _Analyzer, _wait_idle

SOURCE = Path("doc.pdf")
DESTINATION = Path("doc.md")


class _Converter:
    def __init__(self, *errors: Exception, notices: tuple[ResultNotice, ...] = ()) -> None:
        self.errors = list(errors)
        self.notices = notices
        self.requests: list[MarkdownRequest] = []

    def execute(
        self, request: MarkdownRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        self.requests.append(request)
        if self.errors:
            raise self.errors.pop(0)
        return OperationResult((request.destination,), (1,), self.notices)


class _Dialogs:
    def __init__(
        self,
        choice: MarkdownChoice | None,
        *,
        fallback: OcrFallback = OcrFallback.CANCEL,
        save_to: Path | None = DESTINATION,
        conflict: ConflictChoice = ConflictChoice.REPLACE,
    ) -> None:
        self.choice = choice
        self.fallback = fallback
        self.save_to = save_to
        self.conflict_choice = conflict
        self.markdown_calls: list[tuple[Path, int, tuple[int, ...]]] = []
        self.saved: list[tuple[str, Path, str]] = []
        self.messages: list[str] = []
        self.infos: list[str] = []
        self.fallbacks: list[OperationKind] = []
        self.conflicts: list[str] = []

    def markdown_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int]
    ) -> MarkdownChoice | None:
        self.markdown_calls.append((source, total_pages, tuple(scanned_pages)))
        return self.choice

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.saved.append((title, suggested, file_filter))
        return self.save_to

    def message(self, text: str) -> None:
        self.messages.append(text)

    def info(self, text: str) -> None:
        self.infos.append(text)

    def confirm(self, title: str, message: str) -> bool:
        return True

    def conflict(self, file_name: str, alternative: str) -> ConflictChoice:
        self.conflicts.append(file_name)
        return self.conflict_choice

    def ocr_fallback(self, operation: OperationKind, message: str) -> OcrFallback:
        self.fallbacks.append(operation)
        return self.fallback


def _controller(
    qtbot: QtBot, analyzer: _Analyzer, converter: _Converter, dialogs: _Dialogs
) -> tuple[OperationController, MainWindow]:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(12, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(SOURCE)
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    cases = SimpleNamespace(analyze_scanned_pages=analyzer, convert_to_markdown=converter)
    files = SimpleNamespace(list_names=lambda folder: [])
    controller = OperationController(window, runner, cases, files, feedback, dialogs)  # type: ignore[arg-type]
    return controller, window


def test_ribbon_button_starts_the_markdown_flow(qtbot: QtBot) -> None:
    analyzer, converter = _Analyzer(ScanAnalysis(12, ())), _Converter()
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO))
    controller, window = _controller(qtbot, analyzer, converter, dialogs)
    window.bind_operations(controller)
    window.convert_tab.to_markdown_action.trigger()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert dialogs.markdown_calls == [(SOURCE, 12, ())]


def test_full_flow_analysis_dialog_save_and_request(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, (1, 2, 5)))
    converter = _Converter()
    choice = MarkdownChoice(OcrMode.AUTO, "1-6", frozenset({2}), include_page_breaks=True)
    dialogs = _Dialogs(choice)
    controller, _window = _controller(qtbot, analyzer, converter, dialogs)
    controller.to_markdown()
    assert controller.is_running  # el análisis corre en segundo plano
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert analyzer.requests == [ScanAnalysisRequest(SOURCE)]
    assert dialogs.markdown_calls == [(SOURCE, 12, (1, 2, 5))]
    title, suggested, file_filter = dialogs.saved[0]
    assert title == strings_es.FileDialogs.SAVE_MARKDOWN_TITLE
    assert suggested == SOURCE.with_suffix(".md")
    assert file_filter == strings_es.FileDialogs.MARKDOWN_FILTER
    (request,) = converter.requests
    assert request == MarkdownRequest(
        source=SOURCE,
        destination=DESTINATION,
        range_text="1-6",
        mode=OcrMode.AUTO,
        skip_ocr_pages=frozenset({2}),
        options=MarkdownOptions(include_page_breaks=True),
    )
    assert dialogs.messages == []


def test_default_choice_has_no_page_breaks_and_no_skipped_pages(qtbot: QtBot) -> None:
    converter = _Converter()
    controller, _ = _controller(
        qtbot, _Analyzer(ScanAnalysis(12, ())), converter, _Dialogs(MarkdownChoice(OcrMode.AUTO))
    )
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    request = converter.requests[0]
    assert request.options == MarkdownOptions() and request.skip_ocr_pages == frozenset()
    assert request.range_text is None and request.overwrite is False


def test_force_ocr_choice_reaches_the_request(qtbot: QtBot) -> None:
    converter = _Converter()
    controller, _ = _controller(
        qtbot, _Analyzer(ScanAnalysis(12, (1,))), converter, _Dialogs(MarkdownChoice(OcrMode.FORCE_OCR))
    )
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert converter.requests[0].mode is OcrMode.FORCE_OCR


# -- cancelaciones --------------------------------------------------------------------------------


def test_cancelling_the_analysis_opens_nothing(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, ()), wait_for_cancel=True)
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO))
    controller, _ = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_markdown()
    assert analyzer.started.wait(3)
    assert controller._current is not None and controller._current.request_cancel()
    qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)
    assert dialogs.markdown_calls == [] and dialogs.messages == [] and dialogs.saved == []


def test_cancelling_the_options_dialog_starts_nothing(qtbot: QtBot) -> None:
    converter, dialogs = _Converter(), _Dialogs(None)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, (1,))), converter, dialogs)
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.markdown_calls))
    assert dialogs.saved == [] and converter.requests == []


def test_cancelling_the_save_dialog_starts_nothing(qtbot: QtBot) -> None:
    converter = _Converter()
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO), save_to=None)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs)
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.saved))
    assert converter.requests == [] and dialogs.messages == []


def test_analysis_failure_shows_a_message(qtbot: QtBot) -> None:
    from domain.errors import InputUnreadableError
    from domain.file_policy import InputProblem

    analyzer = _Analyzer(InputUnreadableError("doc.pdf", InputProblem.NOT_FOUND))
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO))
    controller, _ = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.messages))
    assert dialogs.markdown_calls == []


def test_a_second_request_while_busy_reports_it(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, ()), wait_for_cancel=True)
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO))
    controller, _ = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_markdown()
    assert analyzer.started.wait(3)
    controller.to_markdown()
    assert dialogs.messages == [strings_es.Dialogs.OPERATION_BUSY]
    assert controller._current is not None
    controller._current.request_cancel()
    qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)


# -- reintentos -----------------------------------------------------------------------------------


def test_existing_file_retries_with_overwrite_after_confirmation(qtbot: QtBot) -> None:
    converter = _Converter(DestinationExistsError("doc.md"))
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO, None, frozenset({4})), conflict=ConflictChoice.REPLACE)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, (4,))), converter, dialogs)
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: len(converter.requests) == 2)
    first, second = converter.requests
    assert first.overwrite is False and second.overwrite is True
    assert second.skip_ocr_pages == frozenset({4}) and second.destination == DESTINATION
    assert dialogs.conflicts == ["doc.md"]


def test_continue_without_ocr_retries_with_the_completed_flag(qtbot: QtBot) -> None:
    converter = _Converter(OcrUnavailableError())
    dialogs = _Dialogs(
        MarkdownChoice(OcrMode.AUTO, None, frozenset({2}), True),
        fallback=OcrFallback.CONTINUE_WITHOUT_OCR,
    )
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, (1, 2))), converter, dialogs)
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: len(converter.requests) == 2)
    first, second = converter.requests
    assert first.mode is OcrMode.AUTO and not first.completed_without_ocr
    assert second.mode is OcrMode.DISABLED and second.completed_without_ocr
    assert second.skip_ocr_pages == frozenset({2})
    assert second.options == MarkdownOptions(include_page_breaks=True)
    assert dialogs.fallbacks == [OperationKind.TO_MARKDOWN]
    assert len(dialogs.markdown_calls) == 1  # el diálogo no se vuelve a abrir


def test_cancel_in_the_ocr_fallback_stops_without_retry(qtbot: QtBot) -> None:
    converter = _Converter(OcrUnavailableError())
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO), fallback=OcrFallback.CANCEL)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, (1,))), converter, dialogs)
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.fallbacks))
    assert len(converter.requests) == 1


def test_conflict_with_another_name_keeps_the_markdown_extension(qtbot: QtBot) -> None:
    converter = _Converter(DestinationExistsError("doc.md"))
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO), conflict=ConflictChoice.USE_ALTERNATIVE)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs)
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: len(converter.requests) == 2)
    assert converter.requests[1].destination.suffix == ".md"
    assert converter.requests[1].overwrite is False


# -- avisos ---------------------------------------------------------------------------------------


def _shown_notices(
    qtbot: QtBot, window: MainWindow, controller: OperationController, converter: _Converter
) -> list[tuple[tuple[Path, ...], tuple[ResultNotice, ...]]]:
    shown: list[tuple[tuple[Path, ...], tuple[ResultNotice, ...]]] = []

    def record(outputs: Sequence[Path], notices: Sequence[ResultNotice] = (), summary: str | None = None) -> None:
        shown.append((tuple(outputs), tuple(notices)))

    window.show_result = record  # type: ignore[method-assign]
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    qtbot.waitUntil(lambda: bool(shown), timeout=3000)
    return shown


def test_scanned_pages_without_text_notice_is_shown_on_completion(qtbot: QtBot) -> None:
    converter = _Converter(notices=(ResultNotice.SCANNED_PAGES_WITHOUT_TEXT,))
    controller, window = _controller(
        qtbot, _Analyzer(ScanAnalysis(12, (1,))), converter, _Dialogs(MarkdownChoice(OcrMode.DISABLED))
    )
    shown = _shown_notices(qtbot, window, controller, converter)
    assert shown == [((DESTINATION,), (ResultNotice.SCANNED_PAGES_WITHOUT_TEXT,))]
    text = MessageCatalog().notice_message(ResultNotice.SCANNED_PAGES_WITHOUT_TEXT)
    assert "no aparecerán" in text and "Markdown" in text


def test_completed_without_ocr_notice_is_shown_on_completion(qtbot: QtBot) -> None:
    converter = _Converter(notices=(ResultNotice.COMPLETED_WITHOUT_OCR,))
    controller, window = _controller(
        qtbot, _Analyzer(ScanAnalysis(12, ())), converter, _Dialogs(MarkdownChoice(OcrMode.AUTO))
    )
    shown = _shown_notices(qtbot, window, controller, converter)
    assert shown == [((DESTINATION,), (ResultNotice.COMPLETED_WITHOUT_OCR,))]


def test_the_confirmation_panel_renders_the_markdown_notice(qtbot: QtBot) -> None:
    from ui.widgets.confirmation_panel import ConfirmationPanel

    class _Opener:
        def open_file(self, path: Path) -> bool:
            return True

        def open_folder(self, path: Path) -> bool:
            return True

    panel = ConfirmationPanel(_Opener(), MessageCatalog())  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.show_result((DESTINATION,), (ResultNotice.SCANNED_PAGES_WITHOUT_TEXT,), None)
    assert "Markdown" in panel.notices_label.text()
