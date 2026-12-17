"""EPUB a PDF en la interfaz: menú «EPUB», diálogo corto, envoltorios de Qt y flujo del controlador."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QToolButton
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult
from application.use_cases.epub_to_pdf import EpubToPdfOutcome, EpubToPdfRequest
from domain.epub_to_pdf import EpubFontSize, EpubPageSize, EpubToPdfOptions
from domain.errors import DestinationExistsError
from domain.ocr_selection import OperationKind
from ui import strings_es
from ui.dialogs.conflict_dialog import ConflictChoice
from ui.dialogs.epub_to_pdf_dialog import EpubToPdfDialog
from ui.main_window import MIN_WINDOW_WIDTH, MainWindow
from ui.operation_controller import _COPIES_OF_OPEN_DOCUMENT, FeedbackServices, OperationController
from ui.ribbon.icons import ICON_NAMES, make_icon
from ui.ribbon.tab_convert import ConvertTab
from ui.workers.qt_operation_runner import QtOperationRunner

SOURCE = Path("libro de ñandú.epub")
DESTINATION = Path("libro de ñandú.pdf")
OPTIONS = EpubToPdfOptions(EpubPageSize.LETTER, EpubFontSize.LARGE)


# --- Menú «EPUB» ------------------------------------------------------------------------------


def test_epub_menu_without_a_pdf(qtbot: QtBot) -> None:
    tab = ConvertTab()
    qtbot.addWidget(tab)
    tab.set_document_open(False)
    assert tab.epub_button.isEnabled()  # fuera de document_tools: siempre disponible
    assert tab.epub_button not in tab.document_tools
    assert tab.from_epub_action.isEnabled()
    assert not tab.to_epub_action.isEnabled()
    assert tab.to_epub_action.toolTip() == strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP
    assert tab.to_epub_action.text() == "PDF a EPUB"
    assert tab.from_epub_action.text() == "EPUB a PDF"
    assert tab.epub_button.text() == "EPUB"
    assert tab.epub_button.popupMode() is QToolButton.ToolButtonPopupMode.InstantPopup
    assert tab.epub_button.menu() is tab.epub_menu
    assert tab.epub_button.minimumWidth() == tab.markdown_button.minimumWidth()
    assert not tab.epub_button.icon().isNull()


def test_epub_menu_with_a_pdf_and_its_signals(qtbot: QtBot) -> None:
    tab = ConvertTab()
    qtbot.addWidget(tab)
    tab.set_document_open(True)
    assert tab.to_epub_action.isEnabled() and tab.from_epub_action.isEnabled()
    assert tab.to_epub_action.toolTip() == strings_es.Ribbon.TO_EPUB.tooltip
    with qtbot.waitSignal(tab.to_epub_requested, timeout=1000):
        tab.to_epub_action.trigger()
    with qtbot.waitSignal(tab.from_epub_requested, timeout=1000):
        tab.from_epub_action.trigger()


def test_closing_the_pdf_disables_only_the_actions_that_need_it(qtbot: QtBot) -> None:
    tab = ConvertTab()
    qtbot.addWidget(tab)
    tab.set_document_open(True)
    tab.set_document_open(False)
    assert not tab.to_epub_action.isEnabled() and not tab.to_markdown_action.isEnabled()
    assert tab.from_epub_action.isEnabled() and tab.from_markdown_action.isEnabled()


def test_the_epub_menu_does_not_change_the_markdown_menu(qtbot: QtBot) -> None:
    tab = ConvertTab()
    qtbot.addWidget(tab)
    tab.set_document_open(True)
    with qtbot.assertNotEmitted(tab.to_markdown_requested), qtbot.assertNotEmitted(
        tab.from_markdown_requested
    ):
        tab.to_epub_action.trigger()
        tab.from_epub_action.trigger()
    assert tab.markdown_menu is not tab.epub_menu
    assert [a.text() for a in tab.markdown_menu.actions()] == ["PDF a Markdown", "Markdown a PDF"]
    assert [a.text() for a in tab.epub_menu.actions()] == ["PDF a EPUB", "EPUB a PDF"]


def test_the_epub_icon_exists_in_both_states(qtbot: QtBot) -> None:
    assert "epub" in ICON_NAMES
    icon = make_icon("epub")
    from PySide6.QtGui import QIcon

    assert not icon.pixmap(32, QIcon.Mode.Normal).isNull()
    assert not icon.pixmap(32, QIcon.Mode.Disabled).isNull()


def test_epub_texts_are_short_and_in_the_tool_catalog() -> None:
    ribbon = strings_es.Ribbon
    for tool in (ribbon.EPUB, ribbon.TO_EPUB, ribbon.FROM_EPUB):
        assert len(tool.tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
        assert tool in ribbon.TOOLS


def test_the_six_convert_buttons_fit_in_the_minimum_window_width(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    window.resize(MIN_WINDOW_WIDTH, 700)
    window.show()
    window.ribbon.setCurrentWidget(window.convert_tab)
    qtbot.wait(30)
    assert window.minimumWidth() == MIN_WINDOW_WIDTH
    tab = window.convert_tab
    assert tab.minimumSizeHint().width() < MIN_WINDOW_WIDTH
    buttons = (
        tab.to_word_button,
        tab.markdown_button,
        tab.epub_button,
        tab.make_searchable_button,
        tab.to_images_button,
        tab.from_images_button,
    )
    assert len({b.height() for b in buttons}) == 1 and len({b.y() for b in buttons}) == 1
    lefts = [b.x() for b in buttons]
    assert lefts == sorted(lefts) and len(set(lefts)) == 6
    assert buttons[-1].geometry().right() < tab.width() <= MIN_WINDOW_WIDTH
    for button in buttons:
        assert button.width() >= button.minimumSizeHint().width()
        for part in button.text().split("\n"):
            assert button.fontMetrics().horizontalAdvance(part) < button.width()  # sin «…»


def test_the_whole_tab_is_blocked_while_an_operation_runs(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    window.set_operation_running(True)
    assert not window.convert_tab.isEnabled()
    window.set_operation_running(False)
    assert window.convert_tab.isEnabled() and window.convert_tab.epub_button.isEnabled()


# --- Diálogo corto ----------------------------------------------------------------------------


def _assert_real_enums(options: EpubToPdfOptions) -> None:
    """``"A4" == EpubPageSize.A4`` es cierto aunque sea un ``str``: se comprueba el tipo."""
    assert isinstance(options.page_size, EpubPageSize)
    assert isinstance(options.font_size, EpubFontSize)
    assert options.page_size.width_pt > 0 and options.font_size.points > 0


def test_dialog_defaults_to_a4_and_normal_font_with_one_click(qtbot: QtBot) -> None:
    dialog = EpubToPdfDialog("mi libro ñ.epub")
    qtbot.addWidget(dialog)
    assert dialog.file_label.text() == "mi libro ñ.epub"
    assert dialog.windowTitle() == "EPUB a PDF"
    assert dialog.options() == EpubToPdfOptions(EpubPageSize.A4, EpubFontSize.NORMAL)
    _assert_real_enums(dialog.options())
    sizes = [dialog.page_size_combo.itemText(i) for i in range(dialog.page_size_combo.count())]
    fonts = [dialog.font_size_combo.itemText(i) for i in range(dialog.font_size_combo.count())]
    assert sizes == ["A4", "Carta"] and fonts == ["Pequeña", "Normal", "Grande"]
    assert "sin internet" in dialog.note_label.text() and "DRM" in dialog.note_label.text()


@pytest.mark.parametrize(
    ("size_index", "font_index", "expected"),
    [
        (1, 0, EpubToPdfOptions(EpubPageSize.LETTER, EpubFontSize.SMALL)),
        (1, 2, EpubToPdfOptions(EpubPageSize.LETTER, EpubFontSize.LARGE)),
        (0, 2, EpubToPdfOptions(EpubPageSize.A4, EpubFontSize.LARGE)),
        (0, 0, EpubToPdfOptions(EpubPageSize.A4, EpubFontSize.SMALL)),
    ],
)
def test_dialog_returns_the_chosen_options(
    qtbot: QtBot, size_index: int, font_index: int, expected: EpubToPdfOptions
) -> None:
    dialog = EpubToPdfDialog("a.epub")
    qtbot.addWidget(dialog)
    dialog.page_size_combo.setCurrentIndex(size_index)
    dialog.font_size_combo.setCurrentIndex(font_index)
    assert dialog.options() == expected
    _assert_real_enums(dialog.options())


def test_dialog_buttons_and_cancel(qtbot: QtBot) -> None:
    dialog = EpubToPdfDialog("a.epub")
    qtbot.addWidget(dialog)
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    cancel = dialog.buttons.button(QDialogButtonBox.StandardButton.Cancel)
    assert ok is not None and cancel is not None
    assert ok.text() == "Convertir a PDF" and cancel.text() == "Cancelar" and ok.isDefault()
    cancel.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    other = EpubToPdfDialog("a.epub")
    qtbot.addWidget(other)
    accept = other.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert accept is not None
    accept.click()
    assert other.result() == QDialog.DialogCode.Accepted


# --- Envoltorios de Qt --------------------------------------------------------------------------


def _qt_dialogs(qtbot: QtBot) -> object:
    from ui.qt_dialogs import QtDialogs

    parent = MainWindow()
    qtbot.addWidget(parent)
    return QtDialogs(parent, MessageCatalog())  # type: ignore[call-arg]


def test_pick_epub_file_filters_epub_and_handles_cancel(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialogs = _qt_dialogs(qtbot)
    seen: list[tuple[str, str]] = []

    def fake(parent: object, title: str, directory: str, file_filter: str) -> tuple[str, str]:
        seen.append((title, file_filter))
        return (str(SOURCE) if len(seen) == 1 else "", file_filter)

    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(fake))
    assert dialogs.pick_epub_file() == SOURCE  # type: ignore[attr-defined]
    assert dialogs.pick_epub_file() is None  # type: ignore[attr-defined]
    assert seen[0] == (
        strings_es.FileDialogs.PICK_EPUB_TITLE,
        strings_es.FileDialogs.EPUB_SOURCE_FILTER,
    )
    assert "*.epub" in strings_es.FileDialogs.EPUB_SOURCE_FILTER


@pytest.mark.parametrize("accepted", [True, False])
def test_epub_to_pdf_options_always_disposes_the_dialog(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, accepted: bool
) -> None:
    import ui.qt_dialogs as module

    disposed: list[object] = []
    monkeypatch.setattr(module, "_dispose", disposed.append)
    monkeypatch.setattr(EpubToPdfDialog, "exec", lambda self: int(accepted))
    dialogs = _qt_dialogs(qtbot)
    result = dialogs.epub_to_pdf_options("a.epub")  # type: ignore[attr-defined]
    assert result == (EpubToPdfOptions() if accepted else None)
    assert len(disposed) == 1 and isinstance(disposed[0], EpubToPdfDialog)


def test_epub_to_pdf_options_disposes_the_dialog_even_if_it_fails(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ui.qt_dialogs as module

    disposed: list[object] = []
    monkeypatch.setattr(module, "_dispose", disposed.append)

    def boom(self: EpubToPdfDialog) -> int:
        raise RuntimeError("fallo")

    monkeypatch.setattr(EpubToPdfDialog, "exec", boom)
    dialogs = _qt_dialogs(qtbot)
    with pytest.raises(RuntimeError):
        dialogs.epub_to_pdf_options("a.epub")  # type: ignore[attr-defined]
    assert len(disposed) == 1


# --- Flujo del controlador ---------------------------------------------------------------------


class _UseCase:
    def __init__(
        self, *, pages: int = 12, toc: int = 0, errors: tuple[Exception, ...] = ()
    ) -> None:
        self.pages = pages
        self.toc = toc
        self.errors = list(errors)
        self.requests: list[EpubToPdfRequest] = []

    def execute(
        self, request: EpubToPdfRequest, progress: ProgressCallback, token: CancellationToken
    ) -> EpubToPdfOutcome:
        self.requests.append(request)
        if self.errors:
            raise self.errors.pop(0)
        return EpubToPdfOutcome(
            OperationResult((request.destination,), (self.pages,)), self.toc
        )


class _Dialogs:
    def __init__(
        self,
        *,
        source: Path | None = SOURCE,
        options: EpubToPdfOptions | None = OPTIONS,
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

    def pick_epub_file(self) -> Path | None:
        self.picks += 1
        return self.source

    def epub_to_pdf_options(self, source_name: str) -> EpubToPdfOptions | None:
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
    cases = SimpleNamespace(epub_to_pdf=use_case)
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
    window.convert_tab.from_epub_action.trigger()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    assert dialogs.option_names == ["libro de ñandú.epub"]


def test_the_request_carries_the_chosen_options_and_a_pdf_destination(qtbot: QtBot) -> None:
    use_case, dialogs = _UseCase(), _Dialogs()
    controller, _window = _controller(qtbot, use_case, dialogs)
    controller.from_epub()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    (request,) = use_case.requests
    assert request == EpubToPdfRequest(SOURCE, DESTINATION, OPTIONS)
    title, suggested, file_filter = dialogs.saved[0]
    assert title == strings_es.FileDialogs.SAVE_PDF_TITLE
    assert suggested == SOURCE.with_suffix(".pdf")
    assert file_filter == strings_es.FileDialogs.PDF_FILTER
    assert dialogs.messages == [] and dialogs.infos == []


def test_a_destination_without_extension_gets_pdf(qtbot: QtBot) -> None:
    use_case = _UseCase()
    controller, _window = _controller(qtbot, use_case, _Dialogs(save_to=Path("resultado")))
    controller.from_epub()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    assert use_case.requests[0].destination == Path("resultado.pdf")


@pytest.mark.parametrize(
    ("pages", "toc", "expected"),
    [
        (12, 3, "Se crearon 12 páginas. Se conservó el índice del libro (3 entradas)."),
        (1, 1, "Se creó 1 página. Se conservó el índice del libro (1 entrada)."),
        (7, 0, "Se crearon 7 páginas."),
        (1, 0, "Se creó 1 página."),
    ],
)
def test_success_summarizes_pages_and_the_kept_index(
    qtbot: QtBot, pages: int, toc: int, expected: str
) -> None:
    use_case, dialogs = _UseCase(pages=pages, toc=toc), _Dialogs()
    controller, window = _controller(qtbot, use_case, dialogs)
    controller.from_epub()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    panel = window.confirmation_panel
    assert panel is not None
    qtbot.waitUntil(lambda: panel.summary_label.text() == expected, timeout=2000)
    assert panel.outputs == (DESTINATION,)
    assert dialogs.messages == []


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
    controller.from_epub()
    assert not controller.is_running and use_case.requests == []
    assert dialogs.messages == [] and dialogs.infos == []
    assert (dialogs.picks, len(dialogs.option_names), len(dialogs.saved)) == {
        "archivo": (1, 0, 0),
        "opciones": (1, 1, 0),
        "destino": (1, 1, 1),
    }[stage]


def test_existing_destination_asks_and_replaces(qtbot: QtBot) -> None:
    use_case = _UseCase(errors=(DestinationExistsError("libro de ñandú.pdf"),))
    dialogs = _Dialogs(conflict=ConflictChoice.REPLACE)
    controller, _window = _controller(qtbot, use_case, dialogs)
    controller.from_epub()
    _wait(qtbot, controller, lambda: len(use_case.requests) == 2)
    assert dialogs.conflicts == ["libro de ñandú.pdf"]
    assert [r.overwrite for r in use_case.requests] == [False, True]
    assert use_case.requests[1].options == OPTIONS


def test_existing_destination_with_another_name_keeps_the_pdf_extension(qtbot: QtBot) -> None:
    use_case = _UseCase(errors=(DestinationExistsError("libro de ñandú.pdf"),))
    controller, _window = _controller(
        qtbot, use_case, _Dialogs(conflict=ConflictChoice.USE_ALTERNATIVE)
    )
    controller.from_epub()
    _wait(qtbot, controller, lambda: len(use_case.requests) == 2)
    assert use_case.requests[1].destination.suffix == ".pdf"
    assert use_case.requests[1].destination != DESTINATION and not use_case.requests[1].overwrite


def test_invalid_epub_shows_the_spanish_message_and_nothing_else(qtbot: QtBot) -> None:
    from domain.errors import EpubDrmProtectedError, InvalidEpubError

    for error, fragment in (
        (InvalidEpubError("libro.epub"), "no es un libro EPUB válido"),
        (EpubDrmProtectedError("libro.epub"), "protección anticopia"),
    ):
        use_case, dialogs = _UseCase(errors=(error,)), _Dialogs()
        controller, _window = _controller(qtbot, use_case, dialogs)
        controller.from_epub()
        _wait(qtbot, controller, lambda: bool(dialogs.messages))
        assert len(dialogs.messages) == 1 and fragment in dialogs.messages[0]
        assert len(use_case.requests) == 1  # sin reintentos


def test_works_with_a_pdf_open_and_never_asks_about_an_unprotected_copy(qtbot: QtBot) -> None:
    use_case, dialogs = _UseCase(), _Dialogs()
    controller, window = _controller(qtbot, use_case, dialogs, open_pdf=True)
    window._document_protected = True
    controller.from_epub()
    _wait(qtbot, controller, lambda: bool(use_case.requests))
    assert dialogs.messages == []
    panel = window.confirmation_panel
    assert panel is not None
    qtbot.waitUntil(lambda: panel.isVisibleTo(window), timeout=2000)
    assert not panel.protection_box.isVisibleTo(window)  # crea un PDF desde un EPUB: no hay copia


def test_the_operation_kind_is_not_a_copy_of_the_open_document() -> None:
    assert OperationKind.FROM_EPUB not in _COPIES_OF_OPEN_DOCUMENT
    assert OperationKind.TO_EPUB in _COPIES_OF_OPEN_DOCUMENT


def test_busy_controller_does_not_start_a_second_flow(qtbot: QtBot) -> None:
    use_case, dialogs = _UseCase(), _Dialogs()
    controller, _window = _controller(qtbot, use_case, dialogs)
    controller._current = object()  # type: ignore[assignment]
    controller.from_epub()
    assert dialogs.picks == 0 and dialogs.messages == [strings_es.Dialogs.OPERATION_BUSY]
    controller._current = None
