"""Flujo de PDF a Word en el controlador: análisis en segundo plano, diálogo y conversión."""
from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace

from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.progress import ProgressCallback
from application.use_cases.analyze_scanned_pages import ScanAnalysis, ScanAnalysisRequest
from application.use_cases.common import OperationResult
from application.use_cases.convert_to_word import WordRequest
from domain.errors import InputUnreadableError, OcrUnavailableError
from domain.file_policy import InputProblem
from domain.ocr_selection import OcrFallback, OcrMode, OperationKind
from ui import strings_es
from ui.dialogs.word_choice import WordChoice
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.workers.qt_operation_runner import QtOperationRunner

SOURCE = Path("doc.pdf")
DESTINATION = Path("doc.docx")


class _Analyzer:
    def __init__(self, result: ScanAnalysis | Exception, *, wait_for_cancel: bool = False) -> None:
        self.result = result
        self.wait_for_cancel = wait_for_cancel
        self.requests: list[ScanAnalysisRequest] = []
        self.threads: list[str] = []
        self.started = threading.Event()

    def execute(
        self, request: ScanAnalysisRequest, progress: ProgressCallback, token: CancellationToken
    ) -> ScanAnalysis:
        self.requests.append(request)
        self.threads.append(threading.current_thread().name)
        self.started.set()
        if self.wait_for_cancel:
            while True:
                token.raise_if_cancelled()
                threading.Event().wait(0.005)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class _Converter:
    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.requests: list[WordRequest] = []

    def execute(
        self, request: WordRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        self.requests.append(request)
        if self.errors:
            raise self.errors.pop(0)
        return OperationResult((request.destination,), (1,), ())


class _Dialogs:
    def __init__(self, choice: WordChoice | None, *, fallback: OcrFallback = OcrFallback.CANCEL) -> None:
        self.choice = choice
        self.fallback = fallback
        self.word_calls: list[tuple[Path, int, tuple[int, ...]]] = []
        self.saved: list[str] = []
        self.messages: list[str] = []
        self.infos: list[str] = []
        self.confirms: list[str] = []
        self.fallbacks: list[OperationKind] = []

    def word_options(self, source: Path, total_pages: int, scanned_pages: Sequence[int]) -> WordChoice | None:
        self.word_calls.append((source, total_pages, tuple(scanned_pages)))
        return self.choice

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.saved.append(title)
        return DESTINATION

    def message(self, text: str) -> None:
        self.messages.append(text)

    def info(self, text: str) -> None:
        self.infos.append(text)

    def confirm(self, title: str, message: str) -> bool:
        self.confirms.append(title)
        return True

    def ocr_fallback(self, operation: OperationKind, message: str) -> OcrFallback:
        self.fallbacks.append(operation)
        return self.fallback


def _controller(
    qtbot: QtBot, analyzer: _Analyzer, converter: _Converter, dialogs: _Dialogs
) -> OperationController:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(12, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(SOURCE)
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    cases = SimpleNamespace(analyze_scanned_pages=analyzer, convert_to_word=converter)
    return OperationController(window, runner, cases, object(), feedback, dialogs)  # type: ignore[arg-type]


def _wait_idle(qtbot: QtBot, controller: OperationController, ready: Callable[[], bool]) -> None:
    qtbot.waitUntil(lambda: ready() and not controller.is_running, timeout=5000)


def test_analysis_runs_in_a_worker_and_feeds_the_dialog_then_the_conversion(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, (1, 2, 5)))
    converter = _Converter()
    choice = WordChoice(OcrMode.AUTO, "1-6", frozenset({2}))
    dialogs = _Dialogs(choice)
    controller = _controller(qtbot, analyzer, converter, dialogs)
    controller.to_word()
    assert controller.is_running  # el análisis aún no terminó: la UI no se bloquea
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert analyzer.requests == [ScanAnalysisRequest(SOURCE)]
    assert threading.main_thread().name not in analyzer.threads
    assert dialogs.word_calls == [(SOURCE, 12, (1, 2, 5))]
    (request,) = converter.requests
    assert request.source == SOURCE and request.destination == DESTINATION
    assert request.mode is OcrMode.AUTO and request.range_text == "1-6"
    assert request.keep_as_image == frozenset({2})
    assert request.completed_without_ocr is False
    assert dialogs.messages == [] and dialogs.confirms == []  # sin diálogos de confirmación extra


def test_cancelling_the_options_dialog_starts_nothing(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, (1,)))
    converter = _Converter()
    dialogs = _Dialogs(None)
    controller = _controller(qtbot, analyzer, converter, dialogs)
    controller.to_word()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.word_calls))
    assert dialogs.saved == [] and converter.requests == []


def test_document_without_scanned_pages_still_gets_the_dialog_without_selector_data(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, ()))
    converter = _Converter()
    dialogs = _Dialogs(WordChoice(OcrMode.AUTO))
    controller = _controller(qtbot, analyzer, converter, dialogs)
    controller.to_word()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert dialogs.word_calls == [(SOURCE, 12, ())]
    assert converter.requests[0].keep_as_image == frozenset()


def test_analysis_failure_shows_a_message_and_never_opens_the_dialog(qtbot: QtBot) -> None:
    analyzer = _Analyzer(InputUnreadableError("doc.pdf", InputProblem.NOT_FOUND))
    dialogs = _Dialogs(WordChoice(OcrMode.AUTO))
    controller = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_word()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.messages))
    assert dialogs.word_calls == []


def test_cancelling_the_analysis_releases_the_ui_without_opening_the_dialog(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, ()), wait_for_cancel=True)
    dialogs = _Dialogs(WordChoice(OcrMode.AUTO))
    controller = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_word()
    assert analyzer.started.wait(3)
    assert controller._current is not None and controller._current.request_cancel()
    qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)
    assert dialogs.word_calls == [] and dialogs.messages == [] and dialogs.saved == []


def test_a_second_request_while_analysing_reports_busy(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, ()), wait_for_cancel=True)
    dialogs = _Dialogs(WordChoice(OcrMode.AUTO))
    controller = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_word()
    assert analyzer.started.wait(3)
    controller.to_word()
    assert dialogs.messages == [strings_es.Dialogs.OPERATION_BUSY]
    assert controller._current is not None
    controller._current.request_cancel()
    qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)


def test_continue_without_ocr_retry_keeps_working_and_preserves_the_kept_pages(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, (1, 2, 5)))
    converter = _Converter(OcrUnavailableError())
    dialogs = _Dialogs(
        WordChoice(OcrMode.AUTO, None, frozenset({2})), fallback=OcrFallback.CONTINUE_WITHOUT_OCR
    )
    controller = _controller(qtbot, analyzer, converter, dialogs)
    controller.to_word()
    _wait_idle(qtbot, controller, lambda: len(converter.requests) == 2)
    first, second = converter.requests
    assert first.mode is OcrMode.AUTO and not first.completed_without_ocr
    assert second.mode is OcrMode.DISABLED and second.completed_without_ocr
    assert second.keep_as_image == frozenset({2})
    assert dialogs.fallbacks == [OperationKind.TO_WORD]
    assert dialogs.word_calls == [(SOURCE, 12, (1, 2, 5))]  # el diálogo no se vuelve a abrir


def test_cancel_in_the_ocr_fallback_stops_without_a_retry(qtbot: QtBot) -> None:
    converter = _Converter(OcrUnavailableError())
    dialogs = _Dialogs(WordChoice(OcrMode.AUTO), fallback=OcrFallback.CANCEL)
    controller = _controller(qtbot, _Analyzer(ScanAnalysis(12, (1,))), converter, dialogs)
    controller.to_word()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.fallbacks))
    assert len(converter.requests) == 1
