"""Markdown a PDF en la interfaz: menú «Markdown», diálogo corto y flujo del controlador."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult
from application.use_cases.markdown_to_pdf import MarkdownToPdfOutcome, MarkdownToPdfRequest
from domain.errors import DestinationExistsError
from domain.markdown_to_pdf import MarkdownMargins, MarkdownPageSize, MarkdownToPdfOptions
from domain.ocr_selection import OperationKind
from ui import strings_es
from ui.dialogs.conflict_dialog import ConflictChoice
from ui.dialogs.markdown_to_pdf_dialog import MarkdownToPdfDialog
from ui.main_window import MIN_WINDOW_WIDTH, MainWindow
from ui.operation_controller import _COPIES_OF_OPEN_DOCUMENT, FeedbackServices, OperationController
from ui.ribbon.tab_convert import ConvertTab
from ui.workers.qt_operation_runner import QtOperationRunner

SOURCE = Path("notas.md")
DESTINATION = Path("notas.pdf")
OPTIONS = MarkdownToPdfOptions(MarkdownPageSize.LETTER, MarkdownMargins.WIDE)


# --- Menú «Markdown» ------------------------------------------------------------------------


def test_markdown_menu_without_a_pdf(qtbot: QtBot) -> None:
    tab = ConvertTab()
    qtbot.addWidget(tab)
    tab.set_document_open(False)
    assert tab.markdown_button.isEnabled()  # fuera de document_tools: siempre disponible
    assert tab.markdown_button not in tab.document_tools
    assert tab.from_markdown_action.isEnabled()
    assert not tab.to_markdown_action.isEnabled()
    assert tab.to_markdown_action.text() == "PDF a Markdown"
    assert tab.from_markdown_action.text() == "Markdown a PDF"
    assert tab.markdown_button.text() == "Markdown"
    assert not tab.markdown_button.icon().isNull()


def test_markdown_menu_actions_emit_their_signals(qtbot: QtBot) -> None:
    tab = ConvertTab()
    qtbot.addWidget(tab)
    tab.set_document_open(True)
    assert tab.to_markdown_action.isEnabled() and tab.from_markdown_action.isEnabled()
    with qtbot.waitSignal(tab.to_markdown_requested, timeout=1000):
        tab.to_markdown_action.trigger()
    with qtbot.waitSignal(tab.from_markdown_requested, timeout=1000):
        tab.from_markdown_action.trigger()


def test_markdown_from_pdf_action_is_disabled_again_when_the_document_closes(qtbot: QtBot) -> None:
    tab = ConvertTab()
    qtbot.addWidget(tab)
    tab.set_document_open(True)
    tab.set_document_open(False)
    assert not tab.to_markdown_action.isEnabled()
    assert tab.from_markdown_action.isEnabled()


def test_tab_is_disabled_as_a_whole_while_an_operation_runs(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    window.set_operation_running(True)
    assert not window.convert_tab.isEnabled()
    window.set_operation_running(False)
    assert window.convert_tab.isEnabled() and window.convert_tab.markdown_button.isEnabled()


def test_min_window_width_stays_within_960_and_convert_tab_fits(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    window.resize(MIN_WINDOW_WIDTH, 700)
    window.show()
    window.ribbon.setCurrentWidget(window.convert_tab)
    qtbot.wait(30)
    assert window.minimumWidth() <= 960
    tab = window.convert_tab
    button = tab.markdown_button
    assert tab.minimumSizeHint().width() < MIN_WINDOW_WIDTH
    assert button.width() >= button.minimumSizeHint().width()
    assert button.fontMetrics().horizontalAdvance(button.text()) < button.width()
    buttons = (
        tab.to_word_button,
        button,
        tab.make_searchable_button,
        tab.to_images_button,
        tab.from_images_button,
    )
    assert len({b.height() for b in buttons}) == 1 and len({b.y() for b in buttons}) == 1
    assert buttons[-1].geometry().right() < tab.width() <= MIN_WINDOW_WIDTH


def test_markdown_strings_respect_the_tooltip_limit() -> None:
    ribbon = strings_es.Ribbon
    for tool in (ribbon.MARKDOWN, ribbon.TO_MARKDOWN, ribbon.FROM_MARKDOWN):
        assert len(tool.tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


# --- Diálogo corto -------------------------------------------------------------------------------


def _assert_real_enums(options: MarkdownToPdfOptions) -> None:
    """``"A4" == MarkdownPageSize.A4`` es cierto aunque sea un ``str``: se comprueba el tipo."""
    assert isinstance(options.page_size, MarkdownPageSize)
    assert isinstance(options.margins, MarkdownMargins)
    assert options.content_width_pt == options.page_size.width_pt - 2 * options.margins.points
    assert options.content_height_pt == options.page_size.height_pt - 2 * options.margins.points


def test_dialog_defaults_to_a4_and_normal_margins_with_one_click(qtbot: QtBot) -> None:
    dialog = MarkdownToPdfDialog("mis notas ñ.md")
    qtbot.addWidget(dialog)
    assert dialog.file_label.text() == "mis notas ñ.md"
    assert dialog.windowTitle() == "Markdown a PDF"
    assert dialog.options() == MarkdownToPdfOptions(MarkdownPageSize.A4, MarkdownMargins.NORMAL)
    _assert_real_enums(dialog.options())
    assert "internet" in dialog.note_label.text()
    texts = [dialog.page_size_combo.itemText(i) for i in range(dialog.page_size_combo.count())]
    assert texts == ["A4", "Carta"]
    texts = [dialog.margins_combo.itemText(i) for i in range(dialog.margins_combo.count())]
    assert texts == ["Estrecho", "Normal", "Amplio"]


@pytest.mark.parametrize(
    ("size_index", "margin_index", "expected"),
    [
        (1, 0, MarkdownToPdfOptions(MarkdownPageSize.LETTER, MarkdownMargins.NARROW)),
        (1, 2, MarkdownToPdfOptions(MarkdownPageSize.LETTER, MarkdownMargins.WIDE)),
        (0, 2, MarkdownToPdfOptions(MarkdownPageSize.A4, MarkdownMargins.WIDE)),
    ],
)
def test_dialog_returns_the_chosen_options(
    qtbot: QtBot, size_index: int, margin_index: int, expected: MarkdownToPdfOptions
) -> None:
    dialog = MarkdownToPdfDialog("a.md")
    qtbot.addWidget(dialog)
    dialog.page_size_combo.setCurrentIndex(size_index)
    dialog.margins_combo.setCurrentIndex(margin_index)
    assert dialog.options() == expected
    _assert_real_enums(dialog.options())


def test_dialog_buttons_and_cancel(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QDialog, QDialogButtonBox

    dialog = MarkdownToPdfDialog("a.md")
    qtbot.addWidget(dialog)
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    cancel = dialog.buttons.button(QDialogButtonBox.StandardButton.Cancel)
    assert ok is not None and cancel is not None
    assert ok.text() == "Convertir a PDF" and cancel.text() == "Cancelar"
    cancel.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    other = MarkdownToPdfDialog("a.md")
    qtbot.addWidget(other)
    ok_button = other.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert ok_button is not None
    ok_button.click()
    assert other.result() == QDialog.DialogCode.Accepted


# --- Flujo del controlador ---------------------------------------------------------------------


class _UseCase:
    def __init__(self, *, skipped: int = 0, errors: tuple[Exception, ...] = ()) -> None:
        self.skipped = skipped
        self.errors = list(errors)
        self.requests: list[MarkdownToPdfRequest] = []

    def execute(
        self, request: MarkdownToPdfRequest, progress: ProgressCallback, token: CancellationToken
    ) -> MarkdownToPdfOutcome:
        self.requests.append(request)
        if self.errors:
            raise self.errors.pop(0)
        return MarkdownToPdfOutcome(
            OperationResult((request.destination,), (2,)), self.skipped
        )


class _Dialogs:
    def __init__(
        self,
        *,
        source: Path | None = SOURCE,
        options: MarkdownToPdfOptions | None = OPTIONS,
        save_to: Path | None = DESTINATION,
        conflict: ConflictChoice = ConflictChoice.REPLACE,
    ) -> None:
        self.source = source
        self.options = options
        self.save_to = save_to
        self.conflict_choice = conflict
        self.option_names: list[str] = []
        self.saved: list[tuple[str, Path, str]] = []
        self.picks = 0
        self.conflicts: list[str] = []
        self.messages: list[str] = []
        self.infos: list[str] = []

    def pick_markdown_file(self) -> Path | None:
        self.picks += 1
        return self.source

    def markdown_to_pdf_options(self, source_name: str) -> MarkdownToPdfOptions | None:
        self.option_names.append(source_name)
        return self.options

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.saved.append((title, suggested, file_filter))
        return self.save_to

    def conflict(self, file_name: str, alternative: str) -> ConflictChoice:
        self.conflicts.append(file_name)
        return self.conflict_choice

    def message(self, text: str) -> None:
        self.messages.append(text)

    def info(self, text: str) -> None:
        self.infos.append(text)


class _Opener:
    def open_path(self, path: Path) -> None: ...

    def reveal_in_folder(self, path: Path) -> None: ...


def _controller(
    qtbot: QtBot, use_case: _UseCase, dialogs: _Dialogs, *, open_pdf: bool = False
) -> tuple[OperationController, MainWindow]:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(5, False, False, True),
        shell_opener=_Opener(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    if open_pdf:
        assert window.open_pdf(Path("doc.pdf"))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    cases = SimpleNamespace(markdown_to_pdf=use_case)
    files = SimpleNamespace(list_names=lambda folder: [])
    controller = OperationController(window, runner, cases, files, feedback, dialogs)  # type: ignore[arg-type]
    return controller, window


def _wait(qtbot: QtBot, controller: OperationController, ready: object) -> None:
    qtbot.waitUntil(lambda: ready() and not controller.is_running, timeout=5000)  # type: ignore[operator]


def test_menu_action_starts_the_flow_without_any_pdf_open(qtbot: QtBot) -> None:
    use_case, dialogs = _UseCase(), _Dialogs()
    controller, window = _controller(qtbot, use_case, dialogs)
    window.bind_operations(controller)
    assert window.document_path is None
    window.convert_tab.from_markdown_action.trigger()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    assert dialogs.option_names == ["notas.md"]


def test_clean_success_passes_the_request_and_shows_no_skipped_notice(qtbot: QtBot) -> None:
    use_case, dialogs = _UseCase(), _Dialogs()
    controller, window = _controller(qtbot, use_case, dialogs)
    controller.from_markdown()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    (request,) = use_case.requests
    assert request == MarkdownToPdfRequest(SOURCE, DESTINATION, OPTIONS)
    title, suggested, file_filter = dialogs.saved[0]
    assert title == strings_es.FileDialogs.SAVE_PDF_TITLE
    assert suggested == SOURCE.with_suffix(".pdf")
    assert file_filter == strings_es.FileDialogs.PDF_FILTER
    panel = window.confirmation_panel
    assert panel is not None
    qtbot.waitUntil(lambda: panel.isVisibleTo(window), timeout=2000)
    assert panel.summary_label.text() == ""
    assert panel.outputs == (DESTINATION,)
    assert dialogs.messages == [] and dialogs.infos == []


@pytest.mark.parametrize(
    ("skipped", "expected"),
    [
        (1, strings_es.MarkdownToPdfDialog.SKIPPED_IMAGES_ONE),
        (3, strings_es.MarkdownToPdfDialog.SKIPPED_IMAGES_MANY.format(count=3)),
    ],
)
def test_success_reports_skipped_images_as_information(
    qtbot: QtBot, skipped: int, expected: str
) -> None:
    use_case, dialogs = _UseCase(skipped=skipped), _Dialogs()
    controller, window = _controller(qtbot, use_case, dialogs)
    controller.from_markdown()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    panel = window.confirmation_panel
    assert panel is not None
    qtbot.waitUntil(lambda: panel.summary_label.text() == expected, timeout=2000)
    assert panel.outputs == (DESTINATION,)
    assert dialogs.messages == []  # es información, no un error


@pytest.mark.parametrize(
    ("dialogs", "stage"),
    [
        (_Dialogs(source=None), "archivo"),
        (_Dialogs(options=None), "opciones"),
        (_Dialogs(save_to=None), "destino"),
    ],
)
def test_cancelling_any_step_launches_nothing(
    qtbot: QtBot, dialogs: _Dialogs, stage: str
) -> None:
    use_case = _UseCase()
    controller, _window = _controller(qtbot, use_case, dialogs)
    controller.from_markdown()
    assert not controller.is_running
    assert use_case.requests == []
    assert dialogs.messages == [] and dialogs.infos == []
    assert (dialogs.picks, len(dialogs.option_names), len(dialogs.saved)) == {
        "archivo": (1, 0, 0),
        "opciones": (1, 1, 0),
        "destino": (1, 1, 1),
    }[stage]


def test_existing_destination_asks_and_replaces(qtbot: QtBot) -> None:
    use_case = _UseCase(errors=(DestinationExistsError("notas.pdf"),))
    dialogs = _Dialogs(conflict=ConflictChoice.REPLACE)
    controller, _window = _controller(qtbot, use_case, dialogs)
    controller.from_markdown()
    _wait(qtbot, controller, lambda: len(use_case.requests) == 2)
    assert dialogs.conflicts == ["notas.pdf"]
    assert [r.overwrite for r in use_case.requests] == [False, True]


def test_works_with_a_pdf_open_and_never_warns_about_unprotected_copy(qtbot: QtBot) -> None:
    use_case, dialogs = _UseCase(), _Dialogs()
    controller, window = _controller(qtbot, use_case, dialogs, open_pdf=True)
    window._document_protected = True
    controller.from_markdown()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    assert dialogs.messages == []


def test_operation_kind_is_not_a_copy_of_the_open_document() -> None:
    assert OperationKind.FROM_MARKDOWN not in _COPIES_OF_OPEN_DOCUMENT


def test_busy_controller_does_not_start_a_second_flow(qtbot: QtBot) -> None:
    use_case, dialogs = _UseCase(), _Dialogs()
    controller, _window = _controller(qtbot, use_case, dialogs)
    controller._current = object()  # type: ignore[assignment]
    controller.from_markdown()
    assert dialogs.picks == 0
    assert dialogs.messages == [strings_es.Dialogs.OPERATION_BUSY]
    controller._current = None
