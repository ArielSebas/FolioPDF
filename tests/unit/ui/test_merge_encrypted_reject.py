"""«Unir» rechaza los PDFs protegidos en cuanto se arrastran o agregan (no entran como tarjeta)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pymupdf
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from domain.errors import PasswordProtectedError
from domain.security import Password
from infrastructure.cache.lru_page_cache import LruPageCache
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.ribbon.tab_merge import MergeTab
from ui.widgets.merge_list_widget import MergeListWidget
from ui.workers.qt_operation_runner import QtOperationRunner
from tests.support.pdf_factory import make_encrypted_pdf, make_text_pdf

SECRET = "Clave-Secreta 2024!"
SINGLE = "El archivo «{name}» está protegido con contraseña. Usa primero «Quitar contraseña» si deseas unirlo."


def names(widget: MergeListWidget) -> list[str]:
    return [path.name for path in widget.paths()]


def fake_check(path: Path) -> bool:
    return path.name.startswith("cifrado")


# -- lista ----------------------------------------------------------------------------------------


def test_without_a_check_the_list_behaves_as_always(qtbot: QtBot) -> None:
    widget = MergeListWidget()
    qtbot.addWidget(widget)
    received: list[object] = []
    widget.encrypted_rejected.connect(received.append)
    assert widget.add_paths([Path("a.pdf"), Path("cifrado.pdf"), Path("nota.txt")]) == 2
    assert names(widget) == ["a.pdf", "cifrado.pdf"] and received == []


def test_encrypted_pdfs_do_not_enter_and_are_reported_by_name(qtbot: QtBot) -> None:
    widget = MergeListWidget(is_encrypted=fake_check)
    qtbot.addWidget(widget)
    received: list[list[str]] = []
    widget.encrypted_rejected.connect(received.append)
    added = widget.add_paths([Path("a.pdf"), Path("cifrado1.pdf"), Path("b.pdf"), Path("cifrado2.pdf")])
    assert added == 2 and names(widget) == ["a.pdf", "b.pdf"]
    assert received == [["cifrado1.pdf", "cifrado2.pdf"]]


def test_only_encrypted_files_add_nothing_but_still_notify(qtbot: QtBot) -> None:
    widget = MergeListWidget(is_encrypted=fake_check)
    qtbot.addWidget(widget)
    received: list[list[str]] = []
    widget.encrypted_rejected.connect(received.append)
    assert widget.add_paths([Path("cifrado.pdf")]) == 0
    assert widget.count() == 0 and received == [["cifrado.pdf"]]


def test_repeated_names_are_reported_once_in_order(qtbot: QtBot) -> None:
    widget = MergeListWidget(is_encrypted=fake_check)
    qtbot.addWidget(widget)
    received: list[list[str]] = []
    widget.encrypted_rejected.connect(received.append)
    widget.add_paths([Path("x/cifrado2.pdf"), Path("y/cifrado1.pdf"), Path("z/cifrado2.pdf")])
    assert received == [["cifrado2.pdf", "cifrado1.pdf"]]


def test_a_check_that_fails_lets_the_file_through(qtbot: QtBot) -> None:
    def broken(path: Path) -> bool:
        raise RuntimeError("no se pudo inspeccionar")

    widget = MergeListWidget(is_encrypted=broken)
    qtbot.addWidget(widget)
    received: list[object] = []
    widget.encrypted_rejected.connect(received.append)
    assert widget.add_paths([Path("a.pdf"), Path("b.pdf")]) == 2
    assert received == []


def test_the_check_can_be_set_after_construction_and_ignores_non_pdfs(qtbot: QtBot) -> None:
    widget = MergeListWidget()
    qtbot.addWidget(widget)
    seen: list[str] = []

    def check(path: Path) -> bool:
        seen.append(path.name)
        return True

    widget.set_encryption_check(check)
    widget.add_paths([Path("nota.txt"), Path("a.pdf")])
    assert seen == ["a.pdf"] and widget.count() == 0


def test_dropping_files_goes_through_the_same_check(qtbot: QtBot, tmp_path: Path) -> None:
    widget = MergeListWidget(is_encrypted=fake_check)
    qtbot.addWidget(widget)
    received: list[list[str]] = []
    widget.encrypted_rejected.connect(received.append)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / n)) for n in ("a.pdf", "cifrado.pdf", "b.pdf")])
    event = QDropEvent(
        QPointF(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.dropEvent(event)
    assert names(widget) == ["a.pdf", "b.pdf"] and received == [["cifrado.pdf"]]


def test_the_merge_tab_exposes_the_check_and_the_signal(qtbot: QtBot) -> None:
    tab = MergeTab(is_encrypted=fake_check)
    qtbot.addWidget(tab)
    received: list[list[str]] = []
    tab.encrypted_rejected.connect(received.append)
    assert tab.add_files([Path("a.pdf"), Path("cifrado.pdf")]) == 1
    assert received == [["cifrado.pdf"]] and tab.files() == [Path("a.pdf")]
    plain = MergeTab()
    qtbot.addWidget(plain)
    assert plain.add_files([Path("cifrado.pdf")]) == 1
    plain.set_encryption_check(fake_check)
    assert plain.add_files([Path("cifrado2.pdf")]) == 0


# -- ventana con el motor real --------------------------------------------------------------------


def owner_only_pdf(path: Path) -> Path:
    plain = make_text_pdf(path.with_name("_base_" + path.name), 2)
    with pymupdf.open(str(plain)) as doc:
        doc.save(str(path), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="propietario", user_pw="")
    plain.unlink()
    return path


def make_window(qtbot: QtBot) -> tuple[MainWindow, PyMuPdfAdapter, list[str]]:
    engine = PyMuPdfAdapter()
    messages: list[str] = []
    window = MainWindow(pdf_engine=engine, page_cache=LruPageCache(5), show_message=messages.append)
    qtbot.addWidget(window)
    return window, engine, messages


def test_window_rejects_a_protected_pdf_even_with_its_password_in_the_session(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, engine, messages = make_window(qtbot)
    plain = make_text_pdf(tmp_path / "normal.pdf", 1)
    locked = make_encrypted_pdf(tmp_path / "cifrado.pdf", SECRET, 1)
    assert engine.authenticate(locked, Password(SECRET))
    assert window.merge_tab.add_files([plain, locked]) == 1
    assert window.merge_tab.files() == [plain]
    assert messages == [SINGLE.format(name="cifrado.pdf")]
    assert str(tmp_path) not in messages[0] and SECRET not in messages[0]


def test_window_rejects_a_protected_pdf_without_a_session_key(qtbot: QtBot, tmp_path: Path) -> None:
    window, _engine, messages = make_window(qtbot)
    locked = make_encrypted_pdf(tmp_path / "cifrado.pdf", SECRET, 1)
    assert window.merge_tab.add_files([locked]) == 0
    assert window.merge_tab.files() == [] and messages == [SINGLE.format(name="cifrado.pdf")]


def test_window_rejects_owner_only_restrictions(qtbot: QtBot, tmp_path: Path) -> None:
    window, _engine, messages = make_window(qtbot)
    restricted = owner_only_pdf(tmp_path / "restringido.pdf")
    assert window.merge_tab.add_files([restricted]) == 0
    assert messages == [SINGLE.format(name="restringido.pdf")]


def test_window_lists_every_rejected_file_and_adds_only_the_plain_ones(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, _engine, messages = make_window(qtbot)
    plain = make_text_pdf(tmp_path / "normal.pdf", 1)
    first = make_encrypted_pdf(tmp_path / "uno.pdf", SECRET, 1)
    second = owner_only_pdf(tmp_path / "dos.pdf")
    assert window.merge_tab.add_files([first, plain, second]) == 1
    assert window.merge_tab.files() == [plain]
    assert len(messages) == 1
    assert "• uno.pdf\n• dos.pdf" in messages[0] and "Quitar contraseña" in messages[0]
    assert str(tmp_path) not in messages[0]


def test_plain_pdfs_are_added_without_any_message(qtbot: QtBot, tmp_path: Path) -> None:
    window, _engine, messages = make_window(qtbot)
    files = [make_text_pdf(tmp_path / "a.pdf", 1), make_text_pdf(tmp_path / "b.pdf", 1)]
    assert window.merge_tab.add_files(files) == 2 and messages == []


def test_a_pdf_that_cannot_be_inspected_is_left_for_merge_to_validate(qtbot: QtBot, tmp_path: Path) -> None:
    window, _engine, messages = make_window(qtbot)
    broken = tmp_path / "roto.pdf"
    broken.write_bytes(b"no es un pdf")
    assert window.merge_tab.add_files([broken]) == 1 and messages == []


def test_window_without_an_engine_keeps_the_old_behaviour(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.merge_tab.add_files([Path("cifrado.pdf")]) == 1


def test_a_password_error_while_inspecting_counts_as_protected(qtbot: QtBot) -> None:
    class Engine:
        def inspect(self, path: Path) -> object:
            raise PasswordProtectedError(path.name)

    window = MainWindow(pdf_engine=Engine(), show_message=lambda text: None)  # type: ignore[arg-type]
    qtbot.addWidget(window)
    assert window.merge_tab.add_files([Path("x.pdf")]) == 0


def test_the_add_button_flow_shows_a_single_message(qtbot: QtBot, tmp_path: Path) -> None:
    window, _engine, messages = make_window(qtbot)
    locked = make_encrypted_pdf(tmp_path / "cifrado.pdf", SECRET, 1)
    plain = make_text_pdf(tmp_path / "normal.pdf", 1)
    dialogs = SimpleNamespace(pick_pdfs=lambda: [locked, plain], message=messages.append)
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    controller = OperationController(window, runner, SimpleNamespace(), SimpleNamespace(), feedback, dialogs)  # type: ignore[arg-type]
    controller.add_merge_files()
    assert window.merge_tab.files() == [plain]
    assert messages == [SINGLE.format(name="cifrado.pdf")]  # una sola vez
