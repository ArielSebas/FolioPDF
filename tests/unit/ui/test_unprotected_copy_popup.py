"""Aviso previo «Copia sin contraseña» al empezar las herramientas que crean un archivo nuevo."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QMessageBox
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.analyze_scanned_pages import ScanAnalysis
from application.use_cases.unlock_pdf import PdfProtection
from ui import strings_es
from ui.dialogs.unprotected_copy_dialog import UnprotectedCopyDecision, UnprotectedCopyDialog
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.workers.qt_operation_runner import QtOperationRunner

from .test_pdf_security_ui import _Unlock
from .test_word_flow import _Analyzer

DOC = Path("C:/docs/informe.pdf")
OTHER = Path("C:/docs/otro.pdf")
_RECORDED = frozenset(
    {
        "choose_folder", "save_file", "searchable_options", "image_options", "word_options",
        "markdown_options", "compress_options", "page_number_options", "watermark_options",
        "protect_options", "unlock_password", "pick_protected_pdf", "images_for_pdf",
        "insert_pages_options",
    }
)


class _Dialogs:
    """Registra el orden de las preguntas; toda pregunta de opciones se cancela (devuelve None)."""

    def __init__(self, *decisions: UnprotectedCopyDecision) -> None:
        self.events: list[str] = []
        self.decisions = list(decisions)
        self.asked_names: list[str] = []

    def confirm_unprotected_copy(self, source_name: str) -> UnprotectedCopyDecision:
        self.events.append("confirm")
        self.asked_names.append(source_name)
        return self.decisions.pop(0) if self.decisions else UnprotectedCopyDecision(True)

    def __getattr__(self, name: str) -> Callable[..., None]:
        if name not in _RECORDED:
            raise AttributeError(name)

        def record(*args: object, **kwargs: object) -> None:
            self.events.append(name)

        return record

    def message(self, text: str) -> None:
        self.events.append("message")

    def info(self, text: str) -> None:
        self.events.append("info")


class _Boom:
    """Caso de uso que no debe ejecutarse."""

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, *args: object, **kwargs: object) -> object:
        self.calls += 1
        raise AssertionError("no debía ejecutarse")


def make(
    qtbot: QtBot, dialogs: _Dialogs, *, protected: bool = True, cases: Any = None
) -> tuple[MainWindow, OperationController, Any]:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(7, protected, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(DOC)
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    used = cases if cases is not None else SimpleNamespace(
        analyze_scanned_pages=_Analyzer(ScanAnalysis(7, (1,))), unlock=_Boom()
    )
    files = SimpleNamespace(
        stat_input=lambda path: SimpleNamespace(size_bytes=1000), list_names=lambda folder: []
    )
    controller = OperationController(window, runner, used, files, feedback, dialogs)  # type: ignore[arg-type]
    return window, controller, used


# Las 8 herramientas con aviso previo: (nombre, cómo se lanza, primera pregunta posterior).
def _run_split(c: OperationController) -> None:
    c.split("1-2")


def _run_extract(c: OperationController) -> None:
    c.extract("1-2")


def _run_delete(c: OperationController) -> None:
    c.delete("1")


def _run_rotate(c: OperationController) -> None:
    c.rotate("", 90)


def _run_word(c: OperationController) -> None:
    c.to_word()


def _run_markdown(c: OperationController) -> None:
    c.to_markdown()


def _run_searchable(c: OperationController) -> None:
    c.make_searchable()


def _run_images(c: OperationController) -> None:
    c.to_images()


def _run_compress(c: OperationController) -> None:
    c.compress()


def _run_number_pages(c: OperationController) -> None:
    c.number_pages()


def _run_watermark(c: OperationController) -> None:
    c.watermark()


def _run_insert_pages(c: OperationController) -> None:
    c.insert_pages()


WITH_POPUP: dict[str, tuple[Callable[[OperationController], None], str]] = {
    "split": (_run_split, "choose_folder"),
    "extract": (_run_extract, "save_file"),
    "delete": (_run_delete, "save_file"),
    "rotate": (_run_rotate, "save_file"),
    "word": (_run_word, "word_options"),
    "markdown": (_run_markdown, "markdown_options"),
    "searchable": (_run_searchable, "searchable_options"),
    "images": (_run_images, "image_options"),
    "compress": (_run_compress, "compress_options"),
    "number_pages": (_run_number_pages, "page_number_options"),
    "watermark": (_run_watermark, "watermark_options"),
    "insert_pages": (_run_insert_pages, "insert_pages_options"),
}


def test_the_popup_covers_exactly_the_twelve_copy_operations() -> None:
    from domain.ocr_selection import OperationKind
    from ui.operation_controller import _COPIES_OF_OPEN_DOCUMENT

    # PDF a EPUB ya está registrado como copia del PDF abierto, pero su flujo en el controlador
    # llega con la interfaz (Paso 3.5): hasta entonces no hay nada que ejecutar aquí. Al añadirlo,
    # se quita de ``PENDING_FLOW`` y se agrega su ejecutor a ``WITH_POPUP``.
    pending_flow = frozenset({OperationKind.TO_EPUB})
    assert pending_flow <= _COPIES_OF_OPEN_DOCUMENT
    assert len(WITH_POPUP) == len(_COPIES_OF_OPEN_DOCUMENT - pending_flow) == 12


def settle(qtbot: QtBot, controller: OperationController) -> None:
    qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)


@pytest.mark.parametrize("tool", WITH_POPUP)
def test_the_popup_comes_before_any_other_dialog_or_analysis(qtbot: QtBot, tool: str) -> None:
    run, first_after = WITH_POPUP[tool]
    dialogs = _Dialogs(UnprotectedCopyDecision(True))
    _window, controller, _cases = make(qtbot, dialogs)
    run(controller)
    qtbot.waitUntil(lambda: first_after in dialogs.events, timeout=5000)
    settle(qtbot, controller)
    assert dialogs.events[0] == "confirm" and dialogs.events[1] == first_after
    assert dialogs.asked_names == ["informe.pdf"]  # solo el nombre, nunca la ruta


@pytest.mark.parametrize("tool", WITH_POPUP)
def test_cancelling_the_popup_stops_everything(qtbot: QtBot, tool: str) -> None:
    run, _first = WITH_POPUP[tool]
    dialogs = _Dialogs(UnprotectedCopyDecision(False))
    _window, controller, cases = make(qtbot, dialogs)
    run(controller)
    qtbot.wait(150)
    assert dialogs.events == ["confirm"]
    assert not controller.is_running
    assert cases.analyze_scanned_pages.requests == []  # ni siquiera se analizó


@pytest.mark.parametrize("tool", ["rotate"])
def test_save_rotation_asks_only_when_the_file_is_about_to_be_created(qtbot: QtBot, tool: str) -> None:
    dialogs = _Dialogs(UnprotectedCopyDecision(True))
    window, controller, _ = make(qtbot, dialogs)
    window.bind_operations(controller)  # type: ignore[arg-type]
    window._rotation_preview = ("", 90)  # el giro solo existe en la vista previa: no avisa
    assert dialogs.events == []
    window._save_rotation()
    qtbot.waitUntil(lambda: "save_file" in dialogs.events, timeout=3000)
    assert dialogs.events[:2] == ["confirm", "save_file"]


def test_remember_skips_the_popup_for_the_same_document(qtbot: QtBot) -> None:
    dialogs = _Dialogs(UnprotectedCopyDecision(True, remember=True))
    _window, controller, _ = make(qtbot, dialogs)
    controller.extract("1-2")
    controller.delete("1")
    controller.to_images()
    assert dialogs.events.count("confirm") == 1
    assert dialogs.events == ["confirm", "save_file", "save_file", "image_options"]


def test_without_remember_every_operation_asks_again(qtbot: QtBot) -> None:
    dialogs = _Dialogs()
    _window, controller, _ = make(qtbot, dialogs)
    controller.extract("1-2")
    controller.delete("1")
    assert dialogs.events.count("confirm") == 2


def test_another_protected_document_asks_again(qtbot: QtBot) -> None:
    dialogs = _Dialogs(UnprotectedCopyDecision(True, remember=True))
    window, controller, _ = make(qtbot, dialogs)
    controller.extract("1-2")
    controller.extract("1-2")
    assert dialogs.events.count("confirm") == 1
    assert window.open_pdf(OTHER)
    controller.extract("1-2")
    assert dialogs.events.count("confirm") == 2 and dialogs.asked_names == ["informe.pdf", "otro.pdf"]


def test_reopening_the_same_document_or_closing_it_forgets_the_choice(qtbot: QtBot) -> None:
    dialogs = _Dialogs(UnprotectedCopyDecision(True, remember=True))
    window, controller, _ = make(qtbot, dialogs)
    controller.extract("1-2")
    assert window.open_pdf(DOC)  # se vuelve a abrir
    controller.extract("1-2")
    assert dialogs.events.count("confirm") == 2
    window.set_document_open(None)  # se cierra
    assert controller._unprotected_acknowledged is None


def test_all_twelve_tools_share_one_acknowledgement_per_document(qtbot: QtBot) -> None:
    dialogs = _Dialogs(UnprotectedCopyDecision(True, remember=True))
    _window, controller, _ = make(qtbot, dialogs)
    for run, _first in WITH_POPUP.values():
        run(controller)
        qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)
    assert dialogs.events.count("confirm") == 1 and dialogs.events[0] == "confirm"


def test_compress_number_and_watermark_no_longer_have_an_inner_yellow_banner(qtbot: QtBot) -> None:
    import inspect

    from PySide6.QtWidgets import QWidget

    from ui.dialogs.compress_options_dialog import CompressOptionsDialog
    from ui.dialogs.page_numbers_dialog import PageNumbersDialog
    from ui.dialogs.watermark_dialog import WatermarkDialog
    from ui.qt_dialogs import QtDialogs

    assert "document_protected" not in inspect.signature(QtDialogs.__init__).parameters
    assert "source_is_protected" not in inspect.getsource(QtDialogs)
    for dialog in (
        CompressOptionsDialog("a.pdf", 3, 1000),
        PageNumbersDialog("a.pdf", 3),
        WatermarkDialog("a.pdf", 3),
    ):
        qtbot.addWidget(dialog)
        assert "source_is_protected" not in inspect.signature(type(dialog).__init__).parameters
        assert [w for w in dialog.findChildren(QWidget) if w.objectName() == "protectionBanner"] == []


@pytest.mark.parametrize(
    "tool", ["protect", "unlock", "merge", "from_images"]
)
def test_tools_that_create_no_unprotected_copy_never_show_the_popup(
    qtbot: QtBot, tool: str
) -> None:
    dialogs = _Dialogs()
    cases = SimpleNamespace(
        analyze_scanned_pages=_Analyzer(ScanAnalysis(7, ())),
        unlock=_Unlock(PdfProtection.NEEDS_PASSWORD),
    )
    _window, controller, _ = make(qtbot, dialogs, cases=cases)
    if tool == "merge":
        controller.merge([Path("C:/docs/a.pdf"), Path("C:/docs/b.pdf")])
    else:
        getattr(controller, tool)()
    qtbot.wait(100)
    assert "confirm" not in dialogs.events
    assert dialogs.events  # la herramienta sí siguió con su propio flujo


@pytest.mark.parametrize("tool", WITH_POPUP)
def test_unprotected_documents_never_see_the_popup(qtbot: QtBot, tool: str) -> None:
    run, first_after = WITH_POPUP[tool]
    dialogs = _Dialogs()
    _window, controller, _ = make(qtbot, dialogs, protected=False)
    run(controller)
    qtbot.waitUntil(lambda: first_after in dialogs.events, timeout=5000)
    assert "confirm" not in dialogs.events


def test_old_fakes_without_the_method_keep_working(qtbot: QtBot) -> None:
    events: list[str] = []
    dialogs = SimpleNamespace(
        save_file=lambda *a: events.append("save_file"), message=lambda text: None, info=lambda text: None
    )
    _window, controller, _ = make(qtbot, dialogs)  # type: ignore[arg-type]
    controller.extract("1-2")
    assert events == ["save_file"]


def test_a_tuple_answer_is_accepted(qtbot: QtBot) -> None:
    dialogs = _Dialogs()
    dialogs.confirm_unprotected_copy = lambda name: (True, True)  # type: ignore[method-assign,assignment]
    _window, controller, _ = make(qtbot, dialogs)
    assert controller._proceed_with_unprotected_copy(DOC) is True
    assert controller._unprotected_acknowledged == DOC


# -- el cuadro de diálogo -------------------------------------------------------------------------


def test_the_dialog_texts_and_default_state(qtbot: QtBot) -> None:
    dialog = UnprotectedCopyDialog("informe.pdf")
    qtbot.addWidget(dialog)
    text = strings_es.UnprotectedCopy
    assert dialog.windowTitle() == "Copia sin contraseña"
    assert "informe.pdf" in dialog.text() and "no conservará esa protección" in dialog.text()
    assert dialog.text().endswith("¿Deseas continuar?")
    assert dialog.remember_check.text() == text.REMEMBER and not dialog.remember_check.isChecked()
    assert dialog.continue_button.text() == "Continuar" and dialog.cancel_button.text() == "Cancelar"
    assert dialog.continue_button.objectName() == "primaryButton"
    assert dialog.defaultButton() is dialog.continue_button


def test_continue_returns_the_checkbox_state(qtbot: QtBot) -> None:
    for checked in (False, True):
        dialog = UnprotectedCopyDialog("a.pdf")
        qtbot.addWidget(dialog)
        dialog.remember_check.setChecked(checked)
        dialog.show()
        dialog.continue_button.click()
        assert dialog.decision() == UnprotectedCopyDecision(True, checked)


def test_cancel_never_remembers_even_if_the_box_is_checked(qtbot: QtBot) -> None:
    dialog = UnprotectedCopyDialog("a.pdf")
    qtbot.addWidget(dialog)
    dialog.remember_check.setChecked(True)
    dialog.show()
    dialog.cancel_button.click()
    assert dialog.decision() == UnprotectedCopyDecision(False, False)


def test_closing_the_window_counts_as_cancel(qtbot: QtBot) -> None:
    dialog = UnprotectedCopyDialog("a.pdf")
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.done(QMessageBox.StandardButton.Cancel)
    assert dialog.decision().proceed is False


def test_qt_dialogs_returns_the_decision_of_the_dialog(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui.qt_dialogs import QtDialogs

    parent = MainWindow()
    qtbot.addWidget(parent)
    dialogs = QtDialogs(parent, MessageCatalog())  # type: ignore[call-arg]

    def fake_exec(self: UnprotectedCopyDialog) -> int:
        self.remember_check.setChecked(True)
        self.continue_button.click()
        return 0

    monkeypatch.setattr(UnprotectedCopyDialog, "exec", fake_exec)
    assert dialogs.confirm_unprotected_copy("informe.pdf") == UnprotectedCopyDecision(True, True)
