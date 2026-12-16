"""Aviso «la copia no conserva la contraseña» en todas las herramientas que crean un PDF o archivo
derivado a partir de un PDF protegido abierto (y solo en ellas)."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.analyze_scanned_pages import ScanAnalysis
from application.use_cases.common import OperationResult, ResultNotice
from application.use_cases.convert_to_markdown import MarkdownRequest
from domain.compression import CompressionResult
from domain.ocr_selection import OcrMode, OperationKind
from domain.page_numbers import PageNumberResult
from domain.security import ProtectPdfOptions, ProtectPdfResult, UnlockPdfResult
from domain.watermark import WatermarkResult
from ui.dialogs.markdown_choice import MarkdownChoice
from ui.main_window import MainWindow
from ui.operation_controller import (
    _COPIES_OF_OPEN_DOCUMENT,
    FeedbackServices,
    OperationController,
    _Pending,
)
from ui.workers.qt_operation_runner import QtOperationRunner

from .test_markdown_flow import _Converter, _Dialogs
from .test_word_flow import _Analyzer, _wait_idle

DOC = Path("C:/docs/informe.pdf")
OUT = Path("C:/out/resultado")


class _Opener:
    def open_path(self, path: Path) -> None: ...

    def reveal_in_folder(self, path: Path) -> None: ...


def _result_for(kind: OperationKind) -> Any:
    if kind is OperationKind.COMPRESS:
        return CompressionResult(OUT, 1000, 600, 7)
    if kind is OperationKind.NUMBER_PAGES:
        return PageNumberResult(OUT, 7, 7)
    if kind is OperationKind.WATERMARK:
        return WatermarkResult(OUT, 7, 7)
    if kind is OperationKind.PROTECT:
        return ProtectPdfResult(OUT, 7, ProtectPdfOptions.create("clave", "clave").permissions)
    if kind is OperationKind.UNLOCK:
        return UnlockPdfResult(OUT, 7)
    return OperationResult((OUT,), (7,))


def _window(qtbot: QtBot, *, protected: bool) -> tuple[MainWindow, OperationController]:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(7, protected, False, True),
        shell_opener=_Opener(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    assert window.open_pdf(DOC) and window.document_protected is protected
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    controller = OperationController(window, runner, SimpleNamespace(), SimpleNamespace(), feedback, _Dialogs(None))  # type: ignore[arg-type]
    return window, controller


def _run(qtbot: QtBot, kind: OperationKind, *, protected: bool) -> bool:
    """Lanza ``kind`` sobre el documento abierto; ``True`` si el panel muestra el aviso."""
    window, controller = _window(qtbot, protected=protected)
    shown: list[Sequence[ResultNotice]] = []
    original = window.show_result

    def spy(outputs: Sequence[Path], notices: Sequence[ResultNotice] = (), summary: str | None = None) -> None:
        shown.append(tuple(notices))
        original(outputs, notices, summary)

    window.show_result = spy  # type: ignore[method-assign]
    result = _result_for(kind)
    # «Insertar páginas» parte del PDF abierto como ``base_source`` (no como ``source``).
    request = (
        SimpleNamespace(base_source=DOC, items=(), destination=OUT)
        if kind is OperationKind.INSERT_PAGES
        else SimpleNamespace(source=DOC, destination=OUT)
    )
    controller._start(_Pending(kind, request, lambda request, progress, token: result))
    qtbot.waitUntil(lambda: bool(shown) and not controller.is_running, timeout=5000)
    panel = window.confirmation_panel
    assert panel is not None
    visible = panel.protection_box.isVisibleTo(window)
    assert visible is (ResultNotice.PROTECTION_NOT_KEPT in shown[0])
    return visible


COPY_KINDS = (
    OperationKind.SPLIT,
    OperationKind.EXTRACT,
    OperationKind.DELETE,
    OperationKind.ROTATE,
    OperationKind.TO_WORD,
    OperationKind.TO_MARKDOWN,
    OperationKind.TO_EPUB,
    OperationKind.MAKE_SEARCHABLE,
    OperationKind.TO_IMAGES,
    OperationKind.COMPRESS,
    OperationKind.NUMBER_PAGES,
    OperationKind.WATERMARK,
    OperationKind.INSERT_PAGES,
)
NOT_COPIES = (
    OperationKind.PROTECT,  # el resultado sí lleva contraseña
    OperationKind.UNLOCK,  # el resultado es justamente la copia sin contraseña
    OperationKind.MERGE,  # no parte de un PDF abierto: Unir rechaza los cifrados
    OperationKind.FROM_IMAGES,  # no parte de un PDF
    OperationKind.FROM_MARKDOWN,  # no parte de un PDF
    OperationKind.FROM_EPUB,  # no parte de un PDF
)


def test_every_operation_is_classified_explicitly() -> None:
    assert set(COPY_KINDS) == _COPIES_OF_OPEN_DOCUMENT
    assert set(COPY_KINDS) | set(NOT_COPIES) == set(OperationKind)  # una nueva operación obliga a decidir


@pytest.mark.parametrize("kind", COPY_KINDS, ids=lambda kind: kind.value)
def test_every_copy_tool_warns_when_the_open_pdf_is_protected(qtbot: QtBot, kind: OperationKind) -> None:
    assert _run(qtbot, kind, protected=True) is True


@pytest.mark.parametrize("kind", COPY_KINDS, ids=lambda kind: kind.value)
def test_no_warning_when_the_open_pdf_is_not_protected(qtbot: QtBot, kind: OperationKind) -> None:
    assert _run(qtbot, kind, protected=False) is False


@pytest.mark.parametrize("kind", (OperationKind.PROTECT, OperationKind.UNLOCK), ids=lambda k: k.value)
def test_protect_and_unlock_never_show_the_warning(qtbot: QtBot, kind: OperationKind) -> None:
    assert _run(qtbot, kind, protected=True) is False


def test_a_tool_applied_to_another_file_does_not_warn(qtbot: QtBot) -> None:
    window, controller = _window(qtbot, protected=True)
    shown: list[Sequence[ResultNotice]] = []
    window.show_result = lambda outputs, notices=(), summary=None: shown.append(tuple(notices))  # type: ignore[method-assign]
    other = SimpleNamespace(source=Path("C:/docs/otro.pdf"), destination=OUT)
    controller._start(_Pending(OperationKind.TO_WORD, other, lambda request, progress, token: _result_for(OperationKind.TO_WORD)))
    qtbot.waitUntil(lambda: bool(shown) and not controller.is_running, timeout=5000)
    assert ResultNotice.PROTECTION_NOT_KEPT not in shown[0]


def test_the_warning_is_not_duplicated_when_the_result_already_carries_it(qtbot: QtBot) -> None:
    window, controller = _window(qtbot, protected=True)
    shown: list[Sequence[ResultNotice]] = []
    window.show_result = lambda outputs, notices=(), summary=None: shown.append(tuple(notices))  # type: ignore[method-assign]
    already = OperationResult((OUT,), (1,), (ResultNotice.PROTECTION_NOT_KEPT, ResultNotice.COMPLETED_WITHOUT_OCR))
    controller._start(
        _Pending(OperationKind.TO_MARKDOWN, SimpleNamespace(source=DOC), lambda request, progress, token: already)
    )
    qtbot.waitUntil(lambda: bool(shown) and not controller.is_running, timeout=5000)
    assert shown[0].count(ResultNotice.PROTECTION_NOT_KEPT) == 1
    assert ResultNotice.COMPLETED_WITHOUT_OCR in shown[0]


@pytest.mark.parametrize("protected", [True, False])
def test_markdown_flow_end_to_end_on_a_protected_document(qtbot: QtBot, protected: bool) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(12, protected, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(DOC)
    converter = _Converter(notices=(ResultNotice.SCANNED_PAGES_WITHOUT_TEXT,))
    dialogs = _Dialogs(MarkdownChoice(OcrMode.AUTO))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    cases = SimpleNamespace(analyze_scanned_pages=_Analyzer(ScanAnalysis(12, ())), convert_to_markdown=converter)
    controller = OperationController(window, runner, cases, SimpleNamespace(), feedback, dialogs)  # type: ignore[arg-type]
    shown: list[Sequence[ResultNotice]] = []
    window.show_result = lambda outputs, notices=(), summary=None: shown.append(tuple(notices))  # type: ignore[method-assign]
    controller.to_markdown()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    qtbot.waitUntil(lambda: bool(shown), timeout=3000)
    assert isinstance(converter.requests[0], MarkdownRequest)
    assert (ResultNotice.PROTECTION_NOT_KEPT in shown[0]) is protected
    assert ResultNotice.SCANNED_PAGES_WITHOUT_TEXT in shown[0]


def test_the_notice_text_says_the_copy_has_no_password() -> None:
    text = MessageCatalog().notice_message(ResultNotice.PROTECTION_NOT_KEPT)
    assert "tenía contraseña" in text and "no la conserva" in text
