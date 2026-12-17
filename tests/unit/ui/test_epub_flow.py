"""PDF a EPUB: diálogo de opciones y flujo del controlador (análisis, guardado, reintentos, avisos)."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.progress import ProgressCallback
from application.use_cases.analyze_scanned_pages import ScanAnalysis, ScanAnalysisRequest
from application.use_cases.common import OperationResult, ResultNotice
from application.use_cases.convert_to_epub import EpubRequest
from domain.errors import DestinationExistsError, OcrUnavailableError
from domain.ocr_selection import OcrFallback, OcrMode, OperationKind
from domain.pdf_to_epub import PdfToEpubOptions
from ui import strings_es
from ui.dialogs.conflict_dialog import ConflictChoice
from ui.dialogs.epub_choice import EpubChoice
from ui.dialogs.markdown_options_dialog import MarkdownOptionsDialog
from ui.dialogs.pdf_to_epub_dialog import PdfToEpubDialog
from ui.dialogs.unprotected_copy_dialog import UnprotectedCopyDecision
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.workers.qt_operation_runner import QtOperationRunner

from .test_word_flow import _Analyzer, _wait_idle
from .test_word_options_dialog import SCANNED, TOTAL

SOURCE = Path("doc.pdf")
DESTINATION = Path("doc.epub")


# --- Diálogo ----------------------------------------------------------------------------------------


def make_dialog(qtbot: QtBot, scanned: list[int] | None = None) -> PdfToEpubDialog:
    dialog = PdfToEpubDialog(TOTAL, SCANNED if scanned is None else scanned)
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def uncheck(dialog: PdfToEpubDialog, page: int) -> None:
    assert dialog.picker is not None
    for row in range(dialog.picker.list.count()):
        item = dialog.picker.list.item(row)
        if int(item.data(Qt.ItemDataRole.UserRole)) == page:
            item.setCheckState(Qt.CheckState.Unchecked)
            return
    raise AssertionError(page)


def labels(dialog: PdfToEpubDialog) -> list[str]:
    return [label.text() for label in dialog.findChildren(QLabel)]


def test_defaults_without_scanned_pages(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=[])
    assert dialog.windowTitle() == strings_es.EpubDialog.TITLE == "PDF a EPUB"
    assert dialog.picker is None and dialog.ocr_radio is None and dialog.skip_radio is None
    assert dialog.page_breaks_check is None and dialog.include_page_breaks is False
    assert dialog.chapters_check.isChecked() and dialog.split_chapters
    assert dialog.chapters_check.text() == "Dividir en capítulos por encabezados"
    assert dialog.title_edit.text() == "" and dialog.author_edit.text() == ""
    assert dialog.epub_choice() == EpubChoice(
        OcrMode.AUTO, None, frozenset(), PdfToEpubOptions(None, None, "es", True)
    )
    assert dialog.buttons.button(dialog.buttons.StandardButton.Ok).text() == "Convertir a EPUB"
    assert dialog.buttons.button(dialog.buttons.StandardButton.Cancel).text() == "Cancelar"


def test_the_note_is_honest_about_complex_layouts(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=[])
    note = dialog.note_label.text()
    assert "escaneadas" in note and "tablas" in note and "diseños complejos" in note
    assert dialog.note_label.wordWrap() and note in labels(dialog)


def test_optional_fields_have_hints_and_a_length_limit(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=[])
    assert "Título (opcional):" in labels(dialog) and "Autor (opcional):" in labels(dialog)
    assert dialog.title_edit.placeholderText() == strings_es.EpubDialog.TITLE_PLACEHOLDER
    assert dialog.author_edit.placeholderText() == strings_es.EpubDialog.AUTHOR_PLACEHOLDER
    dialog.title_edit.setText("x" * 500)
    assert len(dialog.title_edit.text()) == dialog.title_edit.maxLength() == 200


def test_chapters_title_and_author_reach_the_choice(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=[])
    dialog.chapters_check.setChecked(False)
    dialog.title_edit.setText("  Mi libro ñandú  ")
    dialog.author_edit.setText("  Ana Peña ")
    assert dialog.epub_choice().options == PdfToEpubOptions(
        title="Mi libro ñandú", author="Ana Peña", language="es", split_chapters=False
    )


def test_blank_title_and_author_mean_automatic(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=[])
    dialog.title_edit.setText("   ")
    dialog.author_edit.setText("\t")
    options = dialog.epub_choice().options
    assert options.title is None and options.author is None


def test_range_text_reaches_the_choice(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=[])
    dialog.range_edit.setText(" 1-3, 5 ")
    assert dialog.epub_choice().range_text == "1-3, 5"
    dialog.range_edit.setText("")
    assert dialog.epub_choice().range_text is None


def test_an_invalid_range_keeps_the_dialog_open_with_a_message(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=[])
    dialog.range_edit.setText("99")
    dialog.buttons.button(dialog.buttons.StandardButton.Ok).click()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert dialog.error_label.text() != ""


def test_cancel_rejects_the_dialog(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=[])
    dialog.buttons.button(dialog.buttons.StandardButton.Cancel).click()
    assert dialog.result() == QDialog.DialogCode.Rejected


def test_the_extra_fields_sit_between_the_scanned_options_and_the_buttons(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot, scanned=SCANNED)
    layout = dialog.root_layout
    order = [
        layout.indexOf(widget)
        for widget in (
            dialog.picker,
            dialog.chapters_check,
            dialog.title_edit,
            dialog.author_edit,
            dialog.advanced_toggle,
            dialog.note_label,
            dialog.buttons,
        )
    ]
    assert all(index >= 0 for index in order) and order == sorted(order)


def test_scanned_pages_use_the_epub_wording_not_the_markdown_one(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    intro = next(text for text in labels(dialog) if "escaneadas" in text and "libro" in text)
    assert str(len(SCANNED)) in intro and ".md" not in intro and "Markdown" not in intro
    assert dialog.ocr_radio is not None and dialog.skip_radio is not None
    assert "libro" in dialog.ocr_radio.toolTip() and "Markdown" not in dialog.ocr_radio.toolTip()
    assert "libro" in dialog.skip_radio.toolTip() and "Markdown" not in dialog.skip_radio.toolTip()


def test_scanned_pages_default_to_ocr_for_all_of_them(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    assert dialog.ocr_radio is not None and dialog.ocr_radio.isChecked()
    assert dialog.epub_choice() == EpubChoice(OcrMode.AUTO, None, frozenset(), PdfToEpubOptions())


def test_unchecked_scanned_pages_are_skipped(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    uncheck(dialog, 2)
    uncheck(dialog, 9)
    assert dialog.epub_choice().skip_ocr_pages == frozenset({2, 9})
    assert dialog.epub_choice().mode is OcrMode.AUTO


def test_skip_option_skips_every_scanned_page_in_the_range(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    assert dialog.skip_radio is not None
    dialog.skip_radio.setChecked(True)
    assert dialog.epub_choice().skip_ocr_pages == frozenset(SCANNED)
    dialog.range_edit.setText("1-3")  # solo las escaneadas del rango (base 1: páginas 1, 2, 3)
    assert dialog.epub_choice().skip_ocr_pages == frozenset({1, 2})


def test_force_ocr_lives_in_the_advanced_options(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    assert not dialog.advanced_box.isVisible()
    dialog.advanced_toggle.click()
    assert dialog.advanced_box.isVisible()
    dialog.force_check.setChecked(True)
    choice = dialog.epub_choice()
    assert choice.mode is OcrMode.FORCE_OCR and choice.skip_ocr_pages == frozenset()


def test_the_markdown_dialog_keeps_its_own_texts_and_page_breaks(qtbot: QtBot) -> None:
    dialog = MarkdownOptionsDialog(TOTAL, [])
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "PDF a Markdown"
    assert dialog.page_breaks_check is not None and not dialog.include_page_breaks
    dialog.page_breaks_check.setChecked(True)
    assert dialog.include_page_breaks and dialog.choice().include_page_breaks is True


# --- Flujo del controlador -----------------------------------------------------------------------------


class _Converter:
    def __init__(self, *errors: Exception, notices: tuple[ResultNotice, ...] = ()) -> None:
        self.errors = list(errors)
        self.notices = notices
        self.requests: list[EpubRequest] = []

    def execute(
        self, request: EpubRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        self.requests.append(request)
        if self.errors:
            raise self.errors.pop(0)
        return OperationResult((request.destination,), (3,), self.notices)


class _Opener:
    def open_path(self, path: Path) -> None: ...

    def reveal_in_folder(self, path: Path) -> None: ...


class _Dialogs:
    def __init__(
        self,
        choice: EpubChoice | None,
        *,
        fallback: OcrFallback = OcrFallback.CANCEL,
        save_to: Path | None = DESTINATION,
        conflict: ConflictChoice = ConflictChoice.REPLACE,
        proceed: bool = True,
    ) -> None:
        self.choice = choice
        self.fallback = fallback
        self.save_to = save_to
        self.conflict_choice = conflict
        self.proceed = proceed
        self.events: list[str] = []
        self.epub_calls: list[tuple[Path, int, tuple[int, ...]]] = []
        self.saved: list[tuple[str, Path, str]] = []
        self.messages: list[str] = []
        self.infos: list[str] = []
        self.fallbacks: list[OperationKind] = []
        self.conflicts: list[str] = []
        self.asked_names: list[str] = []

    def confirm_unprotected_copy(self, source_name: str) -> UnprotectedCopyDecision:
        self.events.append("confirm")
        self.asked_names.append(source_name)
        return UnprotectedCopyDecision(self.proceed)

    def epub_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int]
    ) -> EpubChoice | None:
        self.events.append("epub_options")
        self.epub_calls.append((source, total_pages, tuple(scanned_pages)))
        return self.choice

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.events.append("save_file")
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
    qtbot: QtBot,
    analyzer: _Analyzer,
    converter: _Converter,
    dialogs: _Dialogs,
    *,
    protected: bool = False,
) -> tuple[OperationController, MainWindow]:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(12, protected, False, True),
        shell_opener=_Opener(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    assert window.open_pdf(SOURCE) and window.document_protected is protected
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    cases = SimpleNamespace(analyze_scanned_pages=analyzer, convert_to_epub=converter)
    files = SimpleNamespace(list_names=lambda folder: [])
    controller = OperationController(window, runner, cases, files, feedback, dialogs)  # type: ignore[arg-type]
    return controller, window


def test_ribbon_action_starts_the_epub_flow(qtbot: QtBot) -> None:
    analyzer, converter = _Analyzer(ScanAnalysis(12, ())), _Converter()
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO))
    controller, window = _controller(qtbot, analyzer, converter, dialogs)
    window.bind_operations(controller)
    window.convert_tab.to_epub_action.trigger()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert dialogs.epub_calls == [(SOURCE, 12, ())]


def test_full_flow_analysis_dialog_save_and_request(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, (1, 2, 5)))
    converter = _Converter()
    options = PdfToEpubOptions(title="Mi libro", author="Ana", split_chapters=False)
    choice = EpubChoice(OcrMode.AUTO, "1-6", frozenset({2}), options)
    dialogs = _Dialogs(choice)
    controller, _window = _controller(qtbot, analyzer, converter, dialogs)
    controller.to_epub()
    assert controller.is_running  # el análisis corre en segundo plano
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert analyzer.requests == [ScanAnalysisRequest(SOURCE)]
    assert dialogs.epub_calls == [(SOURCE, 12, (1, 2, 5))]
    title, suggested, file_filter = dialogs.saved[0]
    assert title == strings_es.FileDialogs.SAVE_EPUB_TITLE
    assert suggested == SOURCE.with_suffix(".epub")
    assert file_filter == strings_es.FileDialogs.EPUB_FILTER
    (request,) = converter.requests
    assert request == EpubRequest(
        source=SOURCE,
        destination=DESTINATION,
        range_text="1-6",
        mode=OcrMode.AUTO,
        skip_ocr_pages=frozenset({2}),
        options=options,
    )
    assert dialogs.messages == []


def test_default_choice_sends_a_plain_request(qtbot: QtBot) -> None:
    converter = _Converter()
    controller, _ = _controller(
        qtbot, _Analyzer(ScanAnalysis(12, ())), converter, _Dialogs(EpubChoice(OcrMode.AUTO))
    )
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    request = converter.requests[0]
    assert request.options == PdfToEpubOptions() and request.skip_ocr_pages == frozenset()
    assert request.range_text is None and request.overwrite is False
    assert request.completed_without_ocr is False


def test_force_ocr_choice_reaches_the_request(qtbot: QtBot) -> None:
    converter = _Converter()
    controller, _ = _controller(
        qtbot, _Analyzer(ScanAnalysis(12, (1,))), converter, _Dialogs(EpubChoice(OcrMode.FORCE_OCR))
    )
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert converter.requests[0].mode is OcrMode.FORCE_OCR


def test_a_destination_without_extension_gets_epub(qtbot: QtBot) -> None:
    converter = _Converter()
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO), save_to=Path("libro"))
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    assert converter.requests[0].destination == Path("libro.epub")


# -- cancelaciones --------------------------------------------------------------------------------


def test_cancelling_the_analysis_opens_nothing(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, ()), wait_for_cancel=True)
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO))
    controller, _ = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_epub()
    assert analyzer.started.wait(3)
    assert controller._current is not None and controller._current.request_cancel()
    qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)
    assert dialogs.epub_calls == [] and dialogs.messages == [] and dialogs.saved == []


def test_cancelling_the_options_dialog_starts_nothing(qtbot: QtBot) -> None:
    converter, dialogs = _Converter(), _Dialogs(None)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, (1,))), converter, dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.epub_calls))
    assert dialogs.saved == [] and converter.requests == []


def test_cancelling_the_save_dialog_starts_nothing(qtbot: QtBot) -> None:
    converter = _Converter()
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO), save_to=None)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.saved))
    assert converter.requests == [] and dialogs.messages == []


def test_analysis_failure_shows_a_message(qtbot: QtBot) -> None:
    from domain.errors import InputUnreadableError
    from domain.file_policy import InputProblem

    analyzer = _Analyzer(InputUnreadableError("doc.pdf", InputProblem.NOT_FOUND))
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO))
    controller, _ = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.messages))
    assert dialogs.epub_calls == []


def test_a_second_request_while_busy_reports_it(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(12, ()), wait_for_cancel=True)
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO))
    controller, _ = _controller(qtbot, analyzer, _Converter(), dialogs)
    controller.to_epub()
    assert analyzer.started.wait(3)
    controller.to_epub()
    assert dialogs.messages == [strings_es.Dialogs.OPERATION_BUSY]
    assert controller._current is not None
    controller._current.request_cancel()
    qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)


def test_without_an_open_pdf_the_action_does_nothing(qtbot: QtBot) -> None:
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO))
    converter = _Converter()
    controller, window = _controller(qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs)
    window.set_document_open(None)
    controller.to_epub()
    qtbot.wait(100)
    assert not controller.is_running and dialogs.events == [] and converter.requests == []


# -- reintentos -----------------------------------------------------------------------------------


def test_existing_file_retries_with_overwrite_and_keeps_every_option(qtbot: QtBot) -> None:
    converter = _Converter(DestinationExistsError("doc.epub"))
    options = PdfToEpubOptions(title="Libro", split_chapters=False)
    dialogs = _Dialogs(
        EpubChoice(OcrMode.AUTO, "2-4", frozenset({4}), options), conflict=ConflictChoice.REPLACE
    )
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, (4,))), converter, dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: len(converter.requests) == 2)
    first, second = converter.requests
    assert first.overwrite is False and second.overwrite is True
    assert second.skip_ocr_pages == frozenset({4}) and second.destination == DESTINATION
    assert second.range_text == "2-4" and second.options == options
    assert dialogs.conflicts == ["doc.epub"]


def test_conflict_with_another_name_keeps_the_epub_extension(qtbot: QtBot) -> None:
    converter = _Converter(DestinationExistsError("doc.epub"))
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO), conflict=ConflictChoice.USE_ALTERNATIVE)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: len(converter.requests) == 2)
    assert converter.requests[1].destination.suffix == ".epub"
    assert converter.requests[1].destination != DESTINATION
    assert converter.requests[1].overwrite is False


def test_destination_is_source_asks_for_another_name_with_the_epub_dialog(qtbot: QtBot) -> None:
    from domain.errors import DestinationIsSourceError

    converter = _Converter(DestinationIsSourceError())
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO))
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: len(converter.requests) == 2)
    assert len(dialogs.saved) == 2
    assert dialogs.saved[1][0] == strings_es.FileDialogs.SAVE_EPUB_TITLE
    assert dialogs.saved[1][2] == strings_es.FileDialogs.EPUB_FILTER


def test_continue_without_ocr_retries_with_the_completed_flag(qtbot: QtBot) -> None:
    converter = _Converter(OcrUnavailableError())
    options = PdfToEpubOptions(author="Ana")
    dialogs = _Dialogs(
        EpubChoice(OcrMode.AUTO, None, frozenset({2}), options),
        fallback=OcrFallback.CONTINUE_WITHOUT_OCR,
    )
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, (1, 2))), converter, dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: len(converter.requests) == 2)
    first, second = converter.requests
    assert first.mode is OcrMode.AUTO and not first.completed_without_ocr
    assert second.mode is OcrMode.DISABLED and second.completed_without_ocr
    assert second.skip_ocr_pages == frozenset({2}) and second.options == options
    assert dialogs.fallbacks == [OperationKind.TO_EPUB]
    assert len(dialogs.epub_calls) == 1  # el diálogo no se vuelve a abrir


def test_cancel_in_the_ocr_fallback_stops_without_retry(qtbot: QtBot) -> None:
    converter = _Converter(OcrUnavailableError())
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO), fallback=OcrFallback.CANCEL)
    controller, _ = _controller(qtbot, _Analyzer(ScanAnalysis(12, (1,))), converter, dialogs)
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: bool(dialogs.fallbacks))
    assert len(converter.requests) == 1


# -- avisos ---------------------------------------------------------------------------------------


def _shown(
    qtbot: QtBot, window: MainWindow, controller: OperationController, converter: _Converter
) -> list[tuple[tuple[Path, ...], tuple[ResultNotice, ...]]]:
    shown: list[tuple[tuple[Path, ...], tuple[ResultNotice, ...]]] = []
    original = window.show_result

    def record(
        outputs: Sequence[Path], notices: Sequence[ResultNotice] = (), summary: str | None = None
    ) -> None:
        shown.append((tuple(outputs), tuple(notices)))
        original(outputs, notices, summary)

    window.show_result = record  # type: ignore[method-assign]
    controller.to_epub()
    _wait_idle(qtbot, controller, lambda: bool(converter.requests))
    qtbot.waitUntil(lambda: bool(shown), timeout=3000)
    return shown


def test_scanned_pages_without_text_notice_names_epub(qtbot: QtBot) -> None:
    converter = _Converter(notices=(ResultNotice.SCANNED_PAGES_WITHOUT_TEXT,))
    controller, window = _controller(
        qtbot,
        _Analyzer(ScanAnalysis(12, (1,))),
        converter,
        _Dialogs(EpubChoice(OcrMode.DISABLED)),
    )
    shown = _shown(qtbot, window, controller, converter)
    assert shown == [((DESTINATION,), (ResultNotice.SCANNED_PAGES_WITHOUT_TEXT,))]
    panel = window.confirmation_panel
    assert panel is not None
    qtbot.waitUntil(lambda: "EPUB" in panel.notices_label.text(), timeout=2000)
    assert "no aparecerán" in panel.notices_label.text()


def test_completed_without_ocr_notice_is_shown_on_completion(qtbot: QtBot) -> None:
    converter = _Converter(notices=(ResultNotice.COMPLETED_WITHOUT_OCR,))
    controller, window = _controller(
        qtbot, _Analyzer(ScanAnalysis(12, ())), converter, _Dialogs(EpubChoice(OcrMode.AUTO))
    )
    shown = _shown(qtbot, window, controller, converter)
    assert shown == [((DESTINATION,), (ResultNotice.COMPLETED_WITHOUT_OCR,))]


# -- PDF protegido ------------------------------------------------------------------------------------


def test_protected_pdf_asks_first_then_continues_and_warns_the_copy_has_no_password(
    qtbot: QtBot,
) -> None:
    converter = _Converter()
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO), proceed=True)
    controller, window = _controller(
        qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs, protected=True
    )
    shown = _shown(qtbot, window, controller, converter)
    assert dialogs.events[:3] == ["confirm", "epub_options", "save_file"]
    assert dialogs.asked_names == ["doc.pdf"]  # solo el nombre, nunca la ruta
    assert shown == [((DESTINATION,), (ResultNotice.PROTECTION_NOT_KEPT,))]
    panel = window.confirmation_panel
    assert panel is not None
    qtbot.waitUntil(lambda: panel.protection_box.isVisibleTo(window), timeout=2000)


def test_cancelling_the_protected_popup_stops_before_any_analysis(qtbot: QtBot) -> None:
    analyzer, converter = _Analyzer(ScanAnalysis(12, ())), _Converter()
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO), proceed=False)
    controller, _ = _controller(qtbot, analyzer, converter, dialogs, protected=True)
    controller.to_epub()
    qtbot.wait(150)
    assert dialogs.events == ["confirm"]
    assert analyzer.requests == [] and converter.requests == [] and not controller.is_running


def test_unprotected_pdf_never_sees_the_popup_nor_the_warning(qtbot: QtBot) -> None:
    converter = _Converter()
    dialogs = _Dialogs(EpubChoice(OcrMode.AUTO))
    controller, window = _controller(qtbot, _Analyzer(ScanAnalysis(12, ())), converter, dialogs)
    shown = _shown(qtbot, window, controller, converter)
    assert "confirm" not in dialogs.events
    assert shown == [((DESTINATION,), ())]
