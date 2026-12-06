"""Seguridad de PDFs en la interfaz: pestaña «Herramientas», diálogos de contraseña, apertura de
PDFs protegidos (reintentar, cancelar, recientes) y el flujo de proteger y quitar contraseña."""
from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.file_store import FileStorePort, InputFileStat
from application.ports.pdf_engine import PdfInfo
from application.use_cases.recent_files import RecentFiles
from application.use_cases.unlock_pdf import PdfProtection, UnlockRequest
from domain.errors import (
    LimitExceededError,
    PasswordProtectedError,
    WrongPasswordError,
)
from domain.security import (
    Password,
    PdfPermissions,
    ProtectPdfOptions,
    ProtectPdfResult,
    UnlockPdfResult,
)
from infrastructure.cache.lru_page_cache import LruPageCache
from ui import strings_es
from ui.dialogs.password_dialogs import PdfPasswordDialog, UnlockPdfDialog
from ui.dialogs.protect_pdf_dialog import DIALOG_WIDTH, ProtectPdfDialog
from ui.main_window import MAX_MIN_WINDOW_WIDTH, MIN_WINDOW_WIDTH, MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.ribbon.icons import ICON_NAMES, make_icon
from ui.ribbon.tab_tools import ToolsTab
from ui.ribbon.tool_button import RibbonToolButton
from ui.styles.loader import apply_stylesheet
from ui.workers.qt_operation_runner import QtOperationRunner

SECRET = "Clave-de-la-prueba-8821"
DOC = Path("C:/docs/informe.pdf")
LOCKED = Path("C:/docs/cifrado.pdf")
WRONG_TEXT = "Contraseña incorrecta. Verifica mayúsculas y vuelve a intentarlo."


def visible_top_levels() -> set[int]:
    return {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()}


# --- pestaña «Herramientas» ---------------------------------------------------------------------


def test_the_tools_tab_has_the_three_buttons(qtbot: QtBot) -> None:
    tab = ToolsTab()
    qtbot.addWidget(tab)
    buttons = [tab.compress_button, tab.protect_button, tab.unlock_button]
    assert [b.text() for b in buttons] == ["Comprimir PDF", "Proteger PDF", "Quitar contraseña"]
    assert {"lock_closed", "lock_open"} <= ICON_NAMES
    assert not make_icon("lock_closed").isNull() and not make_icon("lock_open").isNull()
    for button in buttons:
        assert not button.icon().isNull() and button.accessibleName() == button.text()
        assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    for tool in (strings_es.Ribbon.PROTECT, strings_es.Ribbon.UNLOCK):
        assert tool in strings_es.Ribbon.TOOLS
        assert len(tool.tooltip_with_shortcut()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_protect_needs_a_document_but_unlock_does_not(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    tab = window.tools_tab
    assert not tab.protect_button.isEnabled() and tab.unlock_button.isEnabled()
    assert tab.protect_button.toolTip() == strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP
    assert tab.unlock_button.toolTip() == strings_es.Ribbon.UNLOCK.tooltip
    assert window.open_pdf(DOC)
    assert tab.protect_button.isEnabled() and tab.protect_button.toolTip() == strings_es.Ribbon.PROTECT.tooltip
    window.set_document_open(None)
    assert not tab.protect_button.isEnabled() and tab.unlock_button.isEnabled()


def test_both_buttons_are_blocked_during_an_operation(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(DOC)
    window.set_operation_running(True)
    assert not window.tools_tab.isEnabled()
    assert not window.tools_tab.protect_button.isEnabled()
    assert not window.tools_tab.unlock_button.isEnabled()
    window.set_operation_running(False)
    assert window.tools_tab.protect_button.isEnabled() and window.tools_tab.unlock_button.isEnabled()


def test_the_buttons_trigger_their_actions(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(DOC)
    calls: list[str] = []
    names = (
        "add_merge_files", "merge", "split", "extract", "delete", "rotate", "to_word", "to_markdown",
        "make_searchable", "to_images", "from_images", "feedback", "shutdown", "compress",
    )  # fmt: skip
    actions = SimpleNamespace(
        **{name: (lambda *a, **k: None) for name in names},
        protect=lambda: calls.append("protect"),
        unlock=lambda: calls.append("unlock"),
    )
    window.bind_operations(actions)  # type: ignore[arg-type]
    window.tools_tab.protect_button.click()
    window.tools_tab.unlock_button.click()
    assert calls == ["protect", "unlock"]


def test_the_ribbon_keeps_its_height_and_nothing_overflows_at_960(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        window = MainWindow(validate_pdf=lambda path: PdfInfo(7, False, False, True))
        qtbot.addWidget(window)
        assert window.open_pdf(DOC)
        window.resize(MIN_WINDOW_WIDTH, 700)
        window.show()
        heights: set[int] = set()
        for index in range(window.ribbon.count()):
            window.ribbon.setCurrentIndex(index)
            qtbot.wait(10)
            heights.add(window.ribbon.height())
        assert len(heights) == 1  # misma altura en las cinco pestañas

        window.resize(window.minimumSize())
        window.ribbon.setCurrentWidget(window.tools_tab)
        qtbot.wait(30)
        assert window.minimumWidth() == MIN_WINDOW_WIDTH <= MAX_MIN_WINDOW_WIDTH
        tab = window.tools_tab
        assert tab.minimumSizeHint().width() < MIN_WINDOW_WIDTH
        squeezed = [
            b.text() for b in tab.findChildren(RibbonToolButton) if b.width() < b.minimumSizeHint().width()
        ]
        assert squeezed == []
        rights = [b.mapTo(window, b.rect().topRight()).x() for b in tab.findChildren(RibbonToolButton)]
        assert max(rights) <= window.width()
        assert tab.sizeHint().height() <= window.merge_tab.sizeHint().height()
    finally:
        app.setStyleSheet("")


# --- ProtectPdfDialog --------------------------------------------------------------------------------


def make_protect(qtbot: QtBot) -> ProtectPdfDialog:
    dialog = ProtectPdfDialog("informe largo.pdf", 12)
    qtbot.addWidget(dialog)
    return dialog


def fill(dialog: ProtectPdfDialog, password: str, confirmation: str | None = None) -> None:
    dialog.password_edit.setText(password)
    dialog.confirm_edit.setText(password if confirmation is None else confirmation)


def test_the_dialog_shows_the_name_and_pages_but_no_path(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    assert dialog.file_label.text() == "informe largo.pdf · 12 páginas"
    assert "/" not in dialog.file_label.text() and "\\" not in dialog.file_label.text()
    single = ProtectPdfDialog("a.pdf", 1)
    qtbot.addWidget(single)
    assert single.file_label.text() == "a.pdf · 1 página"


def test_the_dialog_has_a_fixed_compact_width(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    dialog.show()
    assert dialog.minimumWidth() == dialog.maximumWidth() == DIALOG_WIDTH
    assert dialog.minimumHeight() == dialog.maximumHeight() > 0
    assert DIALOG_WIDTH <= 520  # no más ancho que «Comprimir PDF»
    height = dialog.height()
    fill(dialog, "", "")
    dialog.accept()  # aparece el aviso en línea: el alto se recalcula, el ancho no
    assert dialog.width() == DIALOG_WIDTH and dialog.height() > height


def test_every_subwidget_has_a_parent_and_no_ghost_window_appears(qtbot: QtBot) -> None:
    before = visible_top_levels()
    dialog = make_protect(qtbot)
    for widget in dialog.findChildren(QWidget):
        assert widget.parent() is not None, widget
    dialog.show()
    fill(dialog, "abc", "xyz")
    dialog.accept()
    dialog.set_password_visible(True)
    assert visible_top_levels() - before == {id(dialog)}
    dialog.close()
    qtbot.wait(20)
    assert visible_top_levels() - before == set()


def test_empty_and_blank_passwords_are_flagged_inline(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    dialog.show()
    for blank in ("", "     "):
        fill(dialog, blank)
        dialog.accept()
        assert dialog.options() is None and dialog.result() == 0
        assert dialog.error_label.isVisibleTo(dialog)
        assert dialog.error_label.text().startswith("Escribe una contraseña")
        assert dialog.password_edit.property("state") == "error"
        assert dialog.confirm_edit.property("state") != "error"


def test_different_confirmation_is_flagged_on_the_confirmation_field(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    dialog.show()
    fill(dialog, SECRET, SECRET + "x")
    dialog.accept()
    assert dialog.options() is None
    assert "no coinciden" in dialog.error_label.text()
    assert dialog.confirm_edit.property("state") == "error"
    assert dialog.password_edit.property("state") != "error"


def test_a_password_over_the_limit_is_flagged(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    dialog.show()
    fill(dialog, "x" * 41)
    dialog.accept()
    assert dialog.options() is None and "40" in dialog.error_label.text()
    assert dialog.password_edit.property("state") == "error"


def test_editing_clears_the_errors(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    dialog.show()
    fill(dialog, SECRET, "otra")
    dialog.accept()
    assert dialog.error_label.isVisibleTo(dialog)
    dialog.confirm_edit.setText(SECRET)
    assert not dialog.error_label.isVisibleTo(dialog)
    assert dialog.confirm_edit.property("state") != "error"
    dialog.accept()
    assert dialog.options() is not None


def test_the_show_toggle_reveals_and_hides_both_fields(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    from PySide6.QtWidgets import QLineEdit

    assert dialog.password_edit.echoMode() == dialog.confirm_edit.echoMode() == QLineEdit.EchoMode.Password
    dialog.show_check.setChecked(True)
    assert dialog.password_edit.echoMode() == dialog.confirm_edit.echoMode() == QLineEdit.EchoMode.Normal
    dialog.show_check.setChecked(False)
    assert dialog.password_edit.echoMode() == dialog.confirm_edit.echoMode() == QLineEdit.EchoMode.Password
    assert 0 < len(dialog.show_check.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_weak_passwords_get_a_soft_warning_without_blocking(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    dialog.show()
    assert not dialog.strength_label.isVisibleTo(dialog)
    dialog.password_edit.setText("abc")
    assert dialog.strength_label.isVisibleTo(dialog)
    assert dialog.strength_label.text() == "Seguridad: débil"
    assert dialog.strength_label.property("state") == "weak"
    assert dialog.strength_label.toolTip() == strings_es.ProtectDialog.STRENGTH_WEAK_HINT
    dialog.confirm_edit.setText("abc")
    dialog.accept()
    assert dialog.options() is not None  # débil, pero válida
    fill(dialog, "Abcdefgh1234!")
    assert dialog.strength_label.property("state") == "strong"
    dialog.password_edit.setText("")
    assert not dialog.strength_label.isVisibleTo(dialog)


def test_permissions_default_to_allowed_and_are_returned(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    assert dialog.allow_print_check.isChecked() and dialog.allow_copy_check.isChecked()
    assert dialog.allow_print_check.text() == "Permitir imprimir"
    assert dialog.allow_copy_check.text() == "Permitir copiar texto"
    for check in (dialog.allow_print_check, dialog.allow_copy_check):
        assert 0 < len(check.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    dialog.allow_copy_check.setChecked(False)
    fill(dialog, SECRET)
    dialog.accept()
    options = dialog.options()
    assert options is not None and options.password.reveal() == SECRET
    assert options.permissions == PdfPermissions(allow_print=True, allow_copy=False)
    assert dialog.result() == 1


def test_the_fields_are_wiped_after_accepting_and_the_password_stays_hidden(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    fill(dialog, SECRET)
    dialog.accept()
    assert dialog.password_edit.text() == "" and dialog.confirm_edit.text() == ""
    assert SECRET not in repr(dialog.options())


def test_the_warning_band_explains_there_is_no_recovery(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    assert dialog.warning_box.objectName() == "warningBanner"
    assert dialog.warning_label.objectName() == "warningText"
    assert dialog.warning_label.text() == (
        "FolioPDF trabaja 100 % sin conexión. "
        "Si olvidas esta contraseña, no se podrá recuperar el archivo."
    )


def test_cancelling_returns_no_options(qtbot: QtBot) -> None:
    dialog = make_protect(qtbot)
    fill(dialog, SECRET)
    dialog.reject()
    assert dialog.options() is None


# --- diálogos de contraseña al abrir y quitar ---------------------------------------------------------


@pytest.mark.parametrize("kind", [PdfPasswordDialog, UnlockPdfDialog])
def test_prompt_dialogs_are_compact_hidden_and_parented(qtbot: QtBot, kind: type) -> None:
    from PySide6.QtWidgets import QLineEdit

    before = visible_top_levels()
    dialog = kind("cifrado.pdf")
    qtbot.addWidget(dialog)
    for widget in dialog.findChildren(QWidget):
        assert widget.parent() is not None
    dialog.show()
    assert dialog.minimumWidth() == dialog.maximumWidth() == 420
    assert "cifrado.pdf" in dialog.text_label.text() and "C:" not in dialog.text_label.text()
    assert dialog.password_edit.echoMode() == QLineEdit.EchoMode.Password
    dialog.show_check.setChecked(True)
    assert dialog.password_edit.echoMode() == QLineEdit.EchoMode.Normal
    assert visible_top_levels() - before == {id(dialog)}


@pytest.mark.parametrize("kind", [PdfPasswordDialog, UnlockPdfDialog])
def test_prompt_dialogs_return_the_password_or_nothing(qtbot: QtBot, kind: type) -> None:
    dialog = kind("cifrado.pdf")
    qtbot.addWidget(dialog)
    dialog.password_edit.setText(SECRET)
    dialog.accept()
    password = dialog.password()
    assert isinstance(password, Password) and password.reveal() == SECRET
    assert dialog.password_edit.text() == ""
    cancelled = kind("cifrado.pdf")
    qtbot.addWidget(cancelled)
    cancelled.password_edit.setText(SECRET)
    cancelled.reject()
    assert cancelled.password() is None


@pytest.mark.parametrize("kind", [PdfPasswordDialog, UnlockPdfDialog])
def test_prompt_dialogs_explain_a_failed_attempt_and_an_empty_field(qtbot: QtBot, kind: type) -> None:
    dialog = kind("cifrado.pdf", None, WRONG_TEXT)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.error_label.isVisibleTo(dialog) and dialog.error_label.text() == WRONG_TEXT
    assert dialog.password_edit.property("state") == "error"
    dialog.password_edit.setText("x")  # editar limpia el aviso
    assert not dialog.error_label.isVisibleTo(dialog)
    assert dialog.password_edit.property("state") != "error"
    dialog.password_edit.setText("")
    dialog.accept()
    assert dialog.password() is None
    assert dialog.error_label.isVisibleTo(dialog)
    assert dialog.error_label.text() == strings_es.PasswordPrompt.EMPTY


# --- abrir un PDF protegido en la ventana ---------------------------------------------------------------


class Vault:
    """Valida como el motor real: un PDF protegido falla hasta autenticarse con la clave."""

    def __init__(self) -> None:
        self.unlocked: set[Path] = set()
        self.attempts: list[str] = []
        self.fail_after_unlock: Exception | None = None

    def validate(self, path: Path) -> PdfInfo:
        if path == LOCKED:
            if path not in self.unlocked:
                raise PasswordProtectedError(path.name)
            if self.fail_after_unlock is not None:
                raise self.fail_after_unlock
            return PdfInfo(5, True, False, True)
        return PdfInfo(3, False, False, True)

    def authenticate(self, path: Path, password: Password) -> bool:
        self.attempts.append(password.reveal())
        if password.reveal() == SECRET:
            self.unlocked.add(path)
            return True
        return False


class Asker:
    def __init__(self, *answers: str | None) -> None:
        self.answers = list(answers)
        self.hints: list[str] = []
        self.paths: list[Path] = []

    def __call__(self, path: Path, hint: str) -> Password | None:
        self.paths.append(path)
        self.hints.append(hint)
        answer = self.answers.pop(0)
        return Password(answer) if answer is not None else None


class MemoryPort:
    def __init__(self) -> None:
        self.stored: tuple[str, ...] = ()

    def load(self) -> tuple[str, ...]:
        return self.stored

    def save(self, entries: Sequence[str]) -> None:
        self.stored = tuple(entries)


class DiskStats:
    def exists(self, path: Path) -> bool:
        return True

    def stat_input(self, path: Path) -> InputFileStat:
        return InputFileStat(True, True, True, 0)


def make_window(
    qtbot: QtBot,
    vault: Vault,
    asker: Asker | None,
    messages: list[str],
    forgotten: list[Path | None],
    **extra: Any,
) -> MainWindow:
    window = MainWindow(
        validate_pdf=vault.validate,
        authenticate_pdf=vault.authenticate if asker is not None else None,
        forget_password=forgotten.append,
        ask_password=asker,
        show_message=messages.append,
        **extra,
    )
    qtbot.addWidget(window)
    return window


def test_a_protected_pdf_asks_for_the_password_and_opens(qtbot: QtBot) -> None:
    vault, asker, messages, forgotten = Vault(), Asker(SECRET), [], []
    window = make_window(qtbot, vault, asker, messages, forgotten)
    assert window.open_pdf(LOCKED)
    assert window.document_path == LOCKED and window.total_pages == 5
    assert window.document_protected and messages == []
    assert asker.hints == [""] and asker.paths == [LOCKED]
    assert window.tools_tab.protect_button.isEnabled()


def test_a_wrong_password_explains_and_retries_until_it_works(qtbot: QtBot) -> None:
    vault, asker, messages, forgotten = Vault(), Asker("mala", "tampoco", SECRET), [], []
    window = make_window(qtbot, vault, asker, messages, forgotten)
    assert window.open_pdf(LOCKED)
    assert asker.hints == ["", WRONG_TEXT, WRONG_TEXT]
    assert vault.attempts == ["mala", "tampoco", SECRET] and messages == []


def test_cancelling_the_prompt_changes_nothing_and_says_nothing(qtbot: QtBot) -> None:
    vault, asker, messages, forgotten = Vault(), Asker(None), [], []
    window = make_window(qtbot, vault, asker, messages, forgotten)
    assert window.open_pdf(DOC)
    assert not window.open_pdf(LOCKED)
    assert window.document_path == DOC and window.total_pages == 3 and not window.document_protected
    assert messages == [] and vault.attempts == [] and forgotten == []


def test_cancelling_after_a_wrong_attempt_also_leaves_the_document_alone(qtbot: QtBot) -> None:
    vault, asker, messages, forgotten = Vault(), Asker("mala", None), [], []
    window = make_window(qtbot, vault, asker, messages, forgotten)
    assert window.open_pdf(DOC)
    assert not window.open_pdf(LOCKED)
    assert window.document_path == DOC and messages == []


def test_dropping_a_protected_pdf_and_cancelling_is_silent(qtbot: QtBot) -> None:
    vault, asker, messages, forgotten = Vault(), Asker(None), [], []
    window = make_window(qtbot, vault, asker, messages, forgotten)
    window._on_pdfs_dropped([LOCKED])
    assert window.document_path is None and messages == []
    # con la clave correcta el arrastre sí abre
    window2 = make_window(qtbot, Vault(), Asker(SECRET), [], [])
    window2._on_pdfs_dropped([LOCKED])
    assert window2.document_path == LOCKED and window2.document_protected


def test_without_an_authenticator_a_protected_pdf_gets_a_clear_message(qtbot: QtBot) -> None:
    vault, messages, forgotten = Vault(), [], []
    window = make_window(qtbot, vault, None, messages, forgotten)
    assert not window.open_pdf(LOCKED)
    assert len(messages) == 1 and "protegido con contraseña" in messages[0]
    assert "Abrir PDF" in messages[0] and "Quitar contraseña" in messages[0]


def test_a_failure_after_the_password_is_accepted_forgets_it(qtbot: QtBot) -> None:
    vault, asker, messages, forgotten = Vault(), Asker(SECRET), [], []
    vault.fail_after_unlock = LimitExceededError("cifrado.pdf", "pages", 10)
    window = make_window(qtbot, vault, asker, messages, forgotten)
    assert not window.open_pdf(LOCKED)
    assert len(messages) == 1 and forgotten == [LOCKED]
    assert window.document_path is None


def test_replacing_or_closing_the_document_forgets_its_password(qtbot: QtBot) -> None:
    vault, asker, messages, forgotten = Vault(), Asker(SECRET), [], []
    window = make_window(qtbot, vault, asker, messages, forgotten)
    assert window.open_pdf(LOCKED)
    assert forgotten == []
    assert window.open_pdf(DOC)
    assert forgotten == [LOCKED] and not window.document_protected
    window.close()
    assert forgotten[-1] is None  # al cerrar la aplicación se olvidan todas


def test_closing_the_viewer_document_forgets_the_password_too(qtbot: QtBot) -> None:
    vault, asker, messages, forgotten = Vault(), Asker(SECRET), [], []
    window = make_window(qtbot, vault, asker, messages, forgotten)
    assert window.open_pdf(LOCKED)
    window.set_document_open(None)
    assert forgotten == [LOCKED] and not window.document_protected


def test_recents_ask_for_the_password_and_never_store_it(
    qtbot: QtBot, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    port = MemoryPort()
    files: FileStorePort = DiskStats()  # type: ignore[assignment]
    recent = RecentFiles(port, files)
    vault, asker, messages, forgotten = Vault(), Asker("mala", SECRET), [], []
    window = make_window(qtbot, vault, asker, messages, forgotten, recent_files=recent)
    assert window.open_pdf(LOCKED)
    assert recent.list_recent() == (LOCKED,)
    assert port.stored == (str(LOCKED),)  # solo la ruta: ni contraseña ni nada más
    assert "mala" not in repr(port.stored) and SECRET not in repr(port.stored)

    window.set_document_open(None)
    vault.unlocked.clear()
    asker.answers.append(SECRET)
    assert window.open_recent(LOCKED)  # desde «Recientes» también se pide la contraseña
    assert asker.paths == [LOCKED, LOCKED, LOCKED]
    assert SECRET not in caplog.text and "mala" not in caplog.text


# --- apertura real: motor, visor y miniaturas -------------------------------------------------------------


def test_the_real_viewer_opens_a_protected_pdf_after_retrying(qtbot: QtBot, tmp_path: Path) -> None:
    from tests.integration.conftest import RealEnv
    from tests.support.pdf_factory import make_encrypted_pdf

    env = RealEnv(tmp_path)
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, pages=3)
    asker = Asker("mala", SECRET)
    messages: list[str] = []
    window = MainWindow(
        validate_pdf=env.validator.execute,
        pdf_engine=env.engine,
        page_cache=LruPageCache(20),
        authenticate_pdf=env.engine.authenticate,
        forget_password=env.engine.forget_password,
        ask_password=asker,
        show_message=messages.append,
    )
    qtbot.addWidget(window)
    window.resize(1000, 700)
    window.show()
    assert window.open_pdf(locked)
    assert asker.hints == ["", WRONG_TEXT] and messages == []
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: viewer.total_pages == 3, timeout=15000)
    assert window.document_protected

    # al cerrar el documento la contraseña se olvida: el motor vuelve a exigirla
    window.set_document_open(None)
    assert env.engine.inspect(locked).needs_password
    window.close()


def test_recent_thumbnails_never_render_a_protected_pdf(qtbot: QtBot, tmp_path: Path) -> None:
    from application.ports.pdf_engine import RenderedPage  # noqa: F401
    from tests.integration.conftest import RealEnv
    from tests.support.pdf_factory import make_encrypted_pdf, make_text_pdf
    from ui.welcome.recent_thumbnails import RecentThumbnailLoader

    env = RealEnv(tmp_path)
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, pages=2)
    plain = make_text_pdf(env.work / "normal.pdf", 2)
    loader = RecentThumbnailLoader(env.engine)
    delivered: dict[str, Any] = {}

    def ask(name: str, path: Path) -> None:
        loader.request(path, lambda image: delivered.__setitem__(name, image))
        assert loader.wait(15000)

    ask("normal", plain)
    ask("bloqueado", locked)  # sin contraseña: no se abre, sin excepciones
    assert env.engine.authenticate(locked, Password(SECRET))
    ask("abierto", locked)  # aun abierto en la sesión, la primera página no se expone
    loader.shutdown()
    assert delivered["normal"] is not None
    assert delivered["bloqueado"] is None and delivered["abierto"] is None


# --- flujo del controlador: proteger y quitar contraseña -----------------------------------------------------


class _Opener:
    def open_path(self, path: Path) -> None: ...

    def reveal_in_folder(self, path: Path) -> None: ...


class _Dialogs:
    def __init__(
        self,
        options: ProtectPdfOptions | None = None,
        destination: Path | None = Path("C:/out/r.pdf"),
        picked: Path | None = None,
        passwords: Sequence[str | None] = (),
    ) -> None:
        self.options = options
        self.destination = destination
        self.picked = picked
        self.passwords = list(passwords)
        self.suggested: list[Path] = []
        self.asked: list[tuple[str, str]] = []
        self.messages: list[str] = []
        self.protect_asked: list[tuple[Path, int]] = []
        self.rejected: list[tuple[str, str]] = []

    def protect_options(self, source: Path, total_pages: int) -> ProtectPdfOptions | None:
        self.protect_asked.append((source, total_pages))
        return self.options

    def pick_protected_pdf(self) -> Path | None:
        return self.picked

    def unlock_password(
        self, file_name: str, error: str, verify: Any = None
    ) -> Password | None:
        """Como el diálogo real: si ``verify`` rechaza la clave, sigue abierto y se reintenta."""
        self.asked.append((file_name, error))
        while True:
            answer = self.passwords.pop(0)
            if answer is None:
                return None
            reason = verify(Password(answer)) if verify is not None else None
            if reason is None:
                return Password(answer)
            self.rejected.append((answer, reason))

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.suggested.append(suggested)
        return self.destination

    def message(self, text: str) -> None:
        self.messages.append(text)

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


class _Recorder:
    def __init__(self, result: Any = None, errors: Sequence[Exception] = ()) -> None:
        self.requests: list[Any] = []
        self.result = result
        self.errors = list(errors)

    def execute(self, request: Any, progress: Any, token: Any) -> Any:
        self.requests.append(request)
        if self.errors:
            raise self.errors.pop(0)
        return self.result


class _Unlock(_Recorder):
    def __init__(self, protection: PdfProtection, result: Any = None, errors: Sequence[Exception] = ()):
        super().__init__(result, errors)
        self.protection = protection
        self.checked: list[str] = []
        self.verifies = True

    def protection_of(self, source: Path) -> PdfProtection:
        return self.protection

    def check_password(self, source: Path, password: Password) -> None:
        self.checked.append(password.reveal())
        if self.verifies and password.reveal() != SECRET:
            raise WrongPasswordError


def make_controller(
    qtbot: QtBot,
    dialogs: _Dialogs,
    cases: Any,
    *,
    protected_document: bool = False,
    with_document: bool = True,
) -> tuple[MainWindow, OperationController]:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(7, protected_document, False, True),
        shell_opener=_Opener(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    if with_document:
        assert window.open_pdf(DOC)
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    controller = OperationController(window, runner, cases, SimpleNamespace(), feedback, dialogs)  # type: ignore[arg-type]
    return window, controller


def wait_done(qtbot: QtBot, controller: OperationController, recorder: _Recorder) -> None:
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)


def test_protect_asks_options_then_destination_and_shows_the_result(qtbot: QtBot) -> None:
    options = ProtectPdfOptions.create(SECRET, SECRET, allow_print=False)
    recorder = _Recorder(ProtectPdfResult(Path("C:/out/r.pdf"), 7, options.permissions))
    dialogs = _Dialogs(options)
    window, controller = make_controller(qtbot, dialogs, SimpleNamespace(protect=recorder))
    controller.protect()
    wait_done(qtbot, controller, recorder)
    request = recorder.requests[0]
    assert request.source == DOC and request.destination == Path("C:/out/r.pdf")
    assert request.options is options
    assert dialogs.protect_asked == [(DOC, 7)]
    assert dialogs.suggested == [Path("C:/docs/informe_protegido.pdf")]
    panel = window.confirmation_panel
    assert panel is not None and panel.isVisibleTo(window)
    assert "Copia protegida con contraseña (AES-256)" in panel.summary_label.text()
    assert "imprimir" in panel.summary_label.text()
    assert SECRET not in panel.summary_label.text() + repr(request)


def test_cancelling_the_protect_dialog_or_the_save_dialog_starts_nothing(qtbot: QtBot) -> None:
    options = ProtectPdfOptions.create(SECRET, SECRET)
    for dialogs in (_Dialogs(None), _Dialogs(options, destination=None)):
        recorder = _Recorder()
        _window, controller = make_controller(qtbot, dialogs, SimpleNamespace(protect=recorder))
        controller.protect()
        assert recorder.requests == [] and not controller.is_running


def test_unlock_uses_the_open_protected_pdf_directly(qtbot: QtBot) -> None:
    recorder = _Unlock(PdfProtection.OPEN_IN_SESSION, UnlockPdfResult(Path("C:/out/u.pdf"), 7))
    dialogs = _Dialogs(picked=Path("C:/otro/no_debe_usarse.pdf"))
    window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(unlock=recorder), protected_document=True
    )
    assert window.document_protected
    controller.unlock()
    wait_done(qtbot, controller, recorder)
    request = recorder.requests[0]
    assert isinstance(request, UnlockRequest)
    assert request.source == DOC and request.password is None  # usa la sesión
    assert dialogs.asked == []
    assert dialogs.suggested == [Path("C:/docs/informe_sin_contrasena.pdf")]
    panel = window.confirmation_panel
    assert panel is not None
    assert panel.summary_label.text() == (
        "Se guardó una copia sin contraseña. Tu PDF original no cambió."
    )


def test_unlock_without_a_protected_document_picks_a_file_and_asks_the_password(qtbot: QtBot) -> None:
    picked = Path("C:/otro/secreto.pdf")
    recorder = _Unlock(PdfProtection.NEEDS_PASSWORD, UnlockPdfResult(Path("C:/out/u.pdf"), 2))
    dialogs = _Dialogs(picked=picked, passwords=[SECRET])
    _window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(unlock=recorder), with_document=False
    )
    controller.unlock()
    wait_done(qtbot, controller, recorder)
    request = recorder.requests[0]
    assert request.source == picked and request.password is not None
    assert request.password.reveal() == SECRET and SECRET not in repr(request)
    assert dialogs.asked == [("secreto.pdf", "")]
    assert dialogs.suggested == [Path("C:/otro/secreto_sin_contrasena.pdf")]


def test_an_open_plain_pdf_still_offers_the_file_picker(qtbot: QtBot) -> None:
    picked = Path("C:/otro/secreto.pdf")
    recorder = _Unlock(PdfProtection.NEEDS_PASSWORD, UnlockPdfResult(Path("C:/out/u.pdf"), 2))
    dialogs = _Dialogs(picked=picked, passwords=[SECRET])
    window, controller = make_controller(qtbot, dialogs, SimpleNamespace(unlock=recorder))
    assert not window.document_protected
    controller.unlock()
    wait_done(qtbot, controller, recorder)
    assert recorder.requests[0].source == picked


def test_unlock_of_a_pdf_without_password_says_so_and_asks_nothing(qtbot: QtBot) -> None:
    recorder = _Unlock(PdfProtection.NOT_PROTECTED)
    dialogs = _Dialogs(picked=Path("C:/otro/libre.pdf"), passwords=[SECRET])
    _window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(unlock=recorder), with_document=False
    )
    controller.unlock()
    assert recorder.requests == [] and dialogs.asked == [] and dialogs.suggested == []
    assert dialogs.messages == ["Este PDF no tiene contraseña. No hay nada que quitar."]


def test_cancelling_any_unlock_step_starts_nothing(qtbot: QtBot) -> None:
    scenarios = (
        _Dialogs(picked=None),
        _Dialogs(picked=Path("C:/otro/s.pdf"), passwords=[None]),
        _Dialogs(picked=Path("C:/otro/s.pdf"), passwords=[SECRET], destination=None),
    )
    for dialogs in scenarios:
        recorder = _Unlock(PdfProtection.NEEDS_PASSWORD)
        _window, controller = make_controller(
            qtbot, dialogs, SimpleNamespace(unlock=recorder), with_document=False
        )
        controller.unlock()
        assert recorder.requests == [] and not controller.is_running


def test_a_wrong_password_while_unlocking_asks_again_with_the_reason(qtbot: QtBot) -> None:
    recorder = _Unlock(
        PdfProtection.NEEDS_PASSWORD,
        UnlockPdfResult(Path("C:/out/u.pdf"), 2),
        errors=[WrongPasswordError()],
    )
    recorder.verifies = False  # la verificación previa no lo detecta: ``execute`` sí
    dialogs = _Dialogs(picked=Path("C:/otro/s.pdf"), passwords=["mala", SECRET])
    window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(unlock=recorder), with_document=False
    )
    controller.unlock()
    qtbot.waitUntil(lambda: len(recorder.requests) == 2 and not controller.is_running, timeout=5000)
    assert dialogs.asked == [("s.pdf", ""), ("s.pdf", WRONG_TEXT)]
    assert [r.password.reveal() for r in recorder.requests] == ["mala", SECRET]
    assert dialogs.messages == []
    panel = window.confirmation_panel
    assert panel is not None and panel.isVisibleTo(window)


def test_cancelling_the_retry_after_a_wrong_password_ends_quietly(qtbot: QtBot) -> None:
    recorder = _Unlock(PdfProtection.NEEDS_PASSWORD, errors=[WrongPasswordError()])
    recorder.verifies = False
    dialogs = _Dialogs(picked=Path("C:/otro/s.pdf"), passwords=["mala", None])
    _window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(unlock=recorder), with_document=False
    )
    controller.unlock()
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)
    assert len(recorder.requests) == 1 and not controller.is_running


def run_compress(qtbot: QtBot, *, protected: bool) -> str:
    """Comprime el documento abierto y devuelve el texto de avisos del panel de resultado."""
    from domain.compression import CompressionResult

    recorder = _Recorder(CompressionResult(Path("C:/out/c.pdf"), 1000, 600, 7))
    dialogs = _Dialogs(destination=Path("C:/out/c.pdf"))
    dialogs.compress_options = lambda source, pages, size: SimpleNamespace(  # type: ignore[method-assign]
        level="MEDIUM", custom_strength=None
    )
    files = SimpleNamespace(stat_input=lambda path: SimpleNamespace(size_bytes=1000))
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(7, protected, False, True),
        shell_opener=_Opener(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    assert window.open_pdf(DOC) and window.document_protected is protected
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    controller = OperationController(
        window, runner, SimpleNamespace(compress=recorder), files, feedback, dialogs  # type: ignore[arg-type]
    )
    controller.compress()
    wait_done(qtbot, controller, recorder)
    panel = window.confirmation_panel
    assert panel is not None and panel.isVisibleTo(window)
    return panel.protection_label.text() if panel.protection_box.isVisibleTo(window) else ""


def test_tools_on_a_protected_document_warn_that_the_copy_is_not_protected(qtbot: QtBot) -> None:
    notice = run_compress(qtbot, protected=True)
    assert "tenía contraseña" in notice and "no la conserva" in notice
    assert "Proteger PDF" in notice


def test_tools_on_a_plain_document_show_no_protection_warning(qtbot: QtBot) -> None:
    assert run_compress(qtbot, protected=False) == ""


def test_protecting_a_protected_document_shows_no_warning(qtbot: QtBot) -> None:
    options = ProtectPdfOptions.create(SECRET, SECRET)
    recorder = _Recorder(ProtectPdfResult(Path("C:/out/r.pdf"), 7, options.permissions))
    window, controller = make_controller(
        qtbot, _Dialogs(options), SimpleNamespace(protect=recorder), protected_document=True
    )
    controller.protect()
    wait_done(qtbot, controller, recorder)
    panel = window.confirmation_panel
    assert panel is not None and panel.isVisibleTo(window)
    assert not panel.protection_box.isVisibleTo(window)


# --- «Quitar contraseña»: la clave se valida antes de pedir dónde guardar -------------------------------


def wrong_key_verifier(attempts: list[str]) -> Any:
    def verify(password: Password) -> str | None:
        attempts.append(password.reveal())
        return None if password.reveal() == SECRET else WRONG_TEXT

    return verify


def test_a_wrong_key_keeps_the_unlock_dialog_open_with_the_error_inline(qtbot: QtBot) -> None:
    attempts: list[str] = []
    dialog = UnlockPdfDialog("secreto.pdf", None, "", wrong_key_verifier(attempts))
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.password_edit.setText("mala")
    dialog.accept()
    assert dialog.isVisible() and dialog.result() == 0 and dialog.password() is None
    assert dialog.error_label.isVisibleTo(dialog) and dialog.error_label.text() == WRONG_TEXT
    assert dialog.password_edit.property("state") == "error"
    assert dialog.password_edit.selectedText() == "mala"  # lista para escribir encima
    assert dialog.minimumWidth() == dialog.maximumWidth() == 420

    dialog.password_edit.setText(SECRET)  # reintentar limpia el aviso
    assert not dialog.error_label.isVisibleTo(dialog)
    dialog.accept()
    password = dialog.password()
    assert dialog.result() == 1 and password is not None and password.reveal() == SECRET
    assert attempts == ["mala", SECRET]
    assert SECRET not in dialog.error_label.text()


def test_unlock_does_not_ask_where_to_save_until_the_key_is_right(qtbot: QtBot) -> None:
    recorder = _Unlock(PdfProtection.NEEDS_PASSWORD, UnlockPdfResult(Path("C:/out/u.pdf"), 2))
    dialogs = _Dialogs(picked=Path("C:/otro/s.pdf"), passwords=["mala", "tampoco", SECRET])
    saved_when_rejected: list[int] = []
    original = dialogs.unlock_password

    def spy(file_name: str, error: str, verify: Any = None) -> Password | None:
        def counting(password: Password) -> str | None:
            reason = verify(password) if verify is not None else None
            if reason is not None:
                saved_when_rejected.append(len(dialogs.suggested))  # ¿ya se pidió ruta?
            return reason

        return original(file_name, error, counting)

    dialogs.unlock_password = spy  # type: ignore[method-assign]
    _window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(unlock=recorder), with_document=False
    )
    controller.unlock()
    wait_done(qtbot, controller, recorder)
    assert recorder.checked == ["mala", "tampoco", SECRET]
    assert [reason for _key, reason in dialogs.rejected] == [WRONG_TEXT, WRONG_TEXT]
    assert saved_when_rejected == [0, 0]  # «Guardar como» no se abrió con claves malas
    assert len(dialogs.suggested) == 1  # y se abrió una sola vez, con la buena
    assert len(recorder.requests) == 1 and recorder.requests[0].password.reveal() == SECRET


def test_cancelling_after_a_rejected_key_never_asks_for_a_destination(qtbot: QtBot) -> None:
    recorder = _Unlock(PdfProtection.NEEDS_PASSWORD)
    dialogs = _Dialogs(picked=Path("C:/otro/s.pdf"), passwords=["mala", None])
    _window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(unlock=recorder), with_document=False
    )
    controller.unlock()
    assert dialogs.suggested == [] and recorder.requests == [] and not controller.is_running


def test_a_verifier_failure_other_than_a_wrong_key_is_explained_inline(qtbot: QtBot) -> None:
    class Broken(_Unlock):
        def check_password(self, source: Path, password: Password) -> None:
            raise LimitExceededError("s.pdf", "pages", 10)

    recorder = Broken(PdfProtection.NEEDS_PASSWORD)
    dialogs = _Dialogs(picked=Path("C:/otro/s.pdf"), passwords=["x", None])
    _window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(unlock=recorder), with_document=False
    )
    controller.unlock()
    assert dialogs.rejected and "máximo de 10 páginas" in dialogs.rejected[0][1]
    assert dialogs.suggested == []


def test_qt_dialogs_passes_the_verifier_to_the_real_dialog(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui.qt_dialogs import QtDialogs

    parent = QWidget()
    qtbot.addWidget(parent)
    attempts: list[str] = []
    seen: list[tuple[bool, str]] = []

    def fake_exec(self: UnlockPdfDialog) -> int:
        for typed in ("mala", SECRET):
            self.password_edit.setText(typed)
            self.accept()
            seen.append((self.result() == 1, self.error_label.text()))
        return int(self.result())

    monkeypatch.setattr(UnlockPdfDialog, "exec", fake_exec)
    password = QtDialogs(parent).unlock_password("s.pdf", "", wrong_key_verifier(attempts))
    assert password is not None and password.reveal() == SECRET
    assert seen == [(False, WRONG_TEXT), (True, "")] and attempts == ["mala", SECRET]


# --- «Comprimir PDF»: aviso ámbar cuando el PDF abierto tiene contraseña ----------------------------


def make_compress(qtbot: QtBot, protected: bool) -> Any:
    from ui.dialogs.compress_options_dialog import CompressOptionsDialog

    dialog = CompressOptionsDialog("informe.pdf", 7, 1_000_000, source_is_protected=protected)
    qtbot.addWidget(dialog)
    return dialog


def test_the_compress_dialog_warns_when_the_source_is_protected(qtbot: QtBot) -> None:
    from ui.dialogs.compress_options_dialog import DIALOG_WIDTH as COMPRESS_WIDTH

    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        before = visible_top_levels()
        plain = make_compress(qtbot, False)
        plain.show()
        plain_height = plain.height()
        assert not plain.protection_box.isVisibleTo(plain)

        dialog = make_compress(qtbot, True)
        for widget in dialog.findChildren(QWidget):
            assert widget.parent() is not None, widget
        dialog.show()
        qtbot.wait(20)
        assert dialog.protection_box.isVisibleTo(dialog)
        assert dialog.protection_label.text() == (
            "Este PDF tiene contraseña. La copia comprimida se guardará sin contraseña."
        )
        assert dialog.protection_box.objectName() == "protectionBanner"
        assert dialog.minimumWidth() == dialog.maximumWidth() == COMPRESS_WIDTH == 520
        assert dialog.height() > plain_height  # el alto se recalculó para dar sitio al aviso
        label = dialog.protection_label
        assert label.height() >= label.heightForWidth(label.width())  # sin recortes
        box = dialog.protection_box
        assert box.geometry().bottom() < dialog.height() and box.width() <= dialog.width()
        assert visible_top_levels() - before == {id(plain), id(dialog)}  # ninguna ventana suelta
    finally:
        app.setStyleSheet("")


def test_the_amber_band_is_distinct_from_the_red_quality_warning() -> None:
    from ui.styles.loader import read_stylesheet

    qss = read_stylesheet()
    amber = qss[qss.index("QFrame#protectionBanner"):].split("}")[0]
    assert "#fffbeb" in amber and "#fde68a" in amber and "border-radius: 6px" in amber
    assert "#92400e" in qss[qss.index("QLabel#protectionText"):].split("}")[0]
    red = qss[qss.index("QFrame#warningBanner"):].split("}")[0]
    assert "#fef2f2" in red and "#fffbeb" not in red


def test_qt_dialogs_tells_the_compress_dialog_when_the_document_is_protected(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui.dialogs.compress_options_dialog import CompressOptionsDialog
    from ui.qt_dialogs import QtDialogs

    parent = QWidget()
    qtbot.addWidget(parent)
    shown: list[bool] = []

    def fake_exec(self: CompressOptionsDialog) -> int:
        shown.append(self.protection_box.isVisibleTo(self))
        return 0

    monkeypatch.setattr(CompressOptionsDialog, "exec", fake_exec)
    for flag in (True, False):
        QtDialogs(parent, document_protected=lambda flag=flag: flag).compress_options(DOC, 3, 1000)
    QtDialogs(parent).compress_options(DOC, 3, 1000)  # sin saber: no hay aviso
    assert shown == [True, False, False]


# --- panel de confirmación: copia sin contraseña en un recuadro ámbar -------------------------------------


def make_panel(qtbot: QtBot) -> Any:
    from ui.widgets.confirmation_panel import ConfirmationPanel

    host = QWidget()
    qtbot.addWidget(host)
    panel = ConfirmationPanel(_Opener(), MessageCatalog(), host)  # type: ignore[arg-type]
    panel.host_ref = host  # type: ignore[attr-defined]  # el padre vive lo que viva el panel
    host.show()
    return panel


def test_the_confirmation_panel_highlights_the_unprotected_copy(qtbot: QtBot) -> None:
    from application.use_cases.common import ResultNotice

    panel = make_panel(qtbot)
    panel.show_result((Path("C:/out/c.pdf"),), (ResultNotice.PROTECTION_NOT_KEPT,), "resumen")
    assert panel.protection_box.isVisibleTo(panel)
    assert panel.protection_box.objectName() == "protectionBanner"
    assert panel.protection_label.text() == MessageCatalog().notice_message(
        ResultNotice.PROTECTION_NOT_KEPT
    )
    assert "no la conserva" in panel.protection_label.text()
    assert not panel.notices_label.isVisibleTo(panel)  # ya no va como texto plano
    assert panel.protection_box.parent() is panel and panel.protection_label.parent() is panel.protection_box


def test_other_notices_stay_plain_and_both_can_show_together(qtbot: QtBot) -> None:
    from application.use_cases.common import ResultNotice

    panel = make_panel(qtbot)
    panel.show_result((Path("C:/out/c.pdf"),), (ResultNotice.COMPLETED_WITHOUT_OCR,))
    assert panel.notices_label.isVisibleTo(panel) and not panel.protection_box.isVisibleTo(panel)
    panel.show_result(
        (Path("C:/out/c.pdf"),),
        (ResultNotice.COMPLETED_WITHOUT_OCR, ResultNotice.PROTECTION_NOT_KEPT),
    )
    assert panel.notices_label.isVisibleTo(panel) and panel.protection_box.isVisibleTo(panel)
    assert "no la conserva" not in panel.notices_label.text()


def test_the_amber_box_disappears_on_operations_over_plain_pdfs(qtbot: QtBot) -> None:
    from application.use_cases.common import ResultNotice

    panel = make_panel(qtbot)
    panel.show_result((Path("C:/out/c.pdf"),), (ResultNotice.PROTECTION_NOT_KEPT,))
    assert panel.protection_box.isVisibleTo(panel)
    panel.show_result((Path("C:/out/d.pdf"),))
    assert not panel.protection_box.isVisibleTo(panel) and panel.protection_label.text() == ""
    panel.show_result((Path("C:/out/a.pdf"), Path("C:/out/b.pdf")))
    assert not panel.protection_box.isVisibleTo(panel)
