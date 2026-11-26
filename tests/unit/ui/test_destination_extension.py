"""Lo que se guarda siempre lleva la extensión que genera FolioPDF (nunca ``.bat`` y similares)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.analyze_scanned_pages import ScanAnalysis
from application.use_cases.common import OperationResult
from application.use_cases.convert_to_word import WordRequest
from domain.ocr_selection import OcrMode, OperationKind
from ui.dialogs.word_choice import WordChoice
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController, _Pending
from ui.workers.qt_operation_runner import QtOperationRunner


class _Dialogs:
    def __init__(self, typed: str) -> None:
        self.typed = typed
        self.messages: list[str] = []

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        return Path(self.typed) if self.typed else None

    def word_options(self, source: Path, total_pages: int, scanned_pages: Any) -> WordChoice:
        return WordChoice(OcrMode.AUTO)

    def message(self, text: str) -> None:
        self.messages.append(text)

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


class _Recorder:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    def execute(self, request: Any, progress: Any, token: Any) -> Any:
        self.requests.append(request)
        if hasattr(request, "sources") or hasattr(request, "destination"):
            return OperationResult((request.destination,), (1,), ())
        return ScanAnalysis(page_count=3, scanned_pages=())


def _controller(qtbot: QtBot, dialogs: _Dialogs, recorder: _Recorder) -> OperationController:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(Path("doc.pdf"))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    cases = SimpleNamespace(
        merge=recorder, rotate=recorder, convert_to_word=recorder, analyze_scanned_pages=recorder
    )
    return OperationController(window, runner, cases, object(), feedback, dialogs)  # type: ignore[arg-type]


def _wait(qtbot: QtBot, controller: OperationController, recorder: _Recorder) -> None:
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("C:/salida/union", "C:/salida/union.pdf"),
        ("C:/salida/union.pdf", "C:/salida/union.pdf"),
        ("C:/salida/UNION.PDF", "C:/salida/UNION.PDF"),
        ("C:/salida/union.bat", "C:/salida/union.bat.pdf"),
        ("C:/salida/union.cmd", "C:/salida/union.cmd.pdf"),
        ("C:/salida/union.exe", "C:/salida/union.exe.pdf"),
        ("C:/salida/union.lnk", "C:/salida/union.lnk.pdf"),
    ],
)
def test_pdf_destinations_always_end_in_pdf(qtbot: QtBot, typed: str, expected: str) -> None:
    recorder = _Recorder()
    controller = _controller(qtbot, _Dialogs(typed), recorder)
    controller.merge([Path("a.pdf"), Path("b.pdf")])
    _wait(qtbot, controller, recorder)
    assert recorder.requests[0].destination == Path(expected)


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("C:/salida/informe", "C:/salida/informe.docx"),
        ("C:/salida/informe.docx", "C:/salida/informe.docx"),
        ("C:/salida/informe.pdf", "C:/salida/informe.pdf.docx"),
        ("C:/salida/informe.bat", "C:/salida/informe.bat.docx"),
    ],
)
def test_word_destinations_always_end_in_docx(qtbot: QtBot, typed: str, expected: str) -> None:
    recorder = _Recorder()
    controller = _controller(qtbot, _Dialogs(typed), recorder)
    controller.to_word()
    qtbot.waitUntil(lambda: any(isinstance(r, WordRequest) for r in recorder.requests), timeout=5000)
    word = next(r for r in recorder.requests if isinstance(r, WordRequest))
    assert word.destination == Path(expected)


def test_cancelling_the_save_dialog_still_starts_nothing(qtbot: QtBot) -> None:
    recorder = _Recorder()
    controller = _controller(qtbot, _Dialogs(""), recorder)
    controller.merge([Path("a.pdf"), Path("b.pdf")])
    assert recorder.requests == [] and not controller.is_running


@pytest.mark.parametrize(
    ("current", "typed", "expected"),
    [
        ("C:/x/a.docx", "C:/x/otro", "C:/x/otro.docx"),
        ("C:/x/a.DOCX", "C:/x/otro.bat", "C:/x/otro.bat.docx"),
        ("C:/x/a.pdf", "C:/x/otro", "C:/x/otro.pdf"),
        ("C:/x/a.pdf", "C:/x/otro.cmd", "C:/x/otro.cmd.pdf"),
    ],
)
def test_choosing_another_name_after_a_conflict_keeps_the_right_extension(
    qtbot: QtBot, current: str, typed: str, expected: str
) -> None:
    recorder = _Recorder()
    controller = _controller(qtbot, _Dialogs(typed), recorder)
    pending = _Pending(
        OperationKind.TO_WORD,
        WordRequest(source=Path("a.pdf"), destination=Path(current)),
        lambda request, progress, token: OperationResult((), (), ()),
    )
    retry = controller._with_new_destination(pending, Path(current))
    assert retry is not None and retry.request.destination == Path(expected)
    assert retry.request.overwrite is False