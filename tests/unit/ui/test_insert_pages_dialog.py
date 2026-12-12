"""«Insertar páginas»: posición, lista mixta, páginas elegidas, pegado y límites."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImage, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfInfo
from application.use_cases.insert_pages import InsertImageSource, InsertPdfSource
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import (
    EncryptedInsertNotAllowedError,
    InvalidImageCountError,
    LimitExceededError,
    NoPagesSelectedError,
)
from domain.insert_pages import InsertPlacement
from domain.security import Password
from infrastructure.files.atomic_file_store import SCRATCH_PREFIX, AtomicFileStore
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from infrastructure.pdf.session_passwords import SessionPasswords
from infrastructure.system.clock import SystemClock, SystemSleeper
from tests.support.pdf_factory import make_encrypted_pdf, make_text_pdf
from ui import strings_es
from ui.dialogs.insert_pages_dialog import InsertPagesDialog, PdfPagesDialog

CATALOG = MessageCatalog()
TEXT = strings_es.InsertPagesDialog
SECRET = "Clave-Secreta 2024"


class Env:
    """Motor y almacén reales en ``tmp_path``: el portapapeles del sistema no se usa nunca."""

    def __init__(self, root: Path) -> None:
        self.work = root / "documentos"
        self.work.mkdir()
        self.tmp = root / "tmp"
        self.config = AppConfig()
        self.passwords = SessionPasswords()
        self.engine = PyMuPdfAdapter(passwords=self.passwords)
        self.files = AtomicFileStore(
            self.config,
            SystemClock(),
            SystemSleeper(),
            journal_path=root / "journal.json",
            tmp_dir=self.tmp,
        )
        self.validator = ValidateInputFile(self.files, self.engine, self.config)
        self.pdfs: list[Path] = []
        self.images: list[Path] = []
        self.mime: QMimeData | None = None

    def pdf(self, name: str, pages: int) -> Path:
        return make_text_pdf(self.work / name, pages)

    def image(self, name: str, size: tuple[int, int] = (20, 20), fmt: str = "PNG") -> Path:
        path = self.work / name
        picture = QImage(size[0], size[1], QImage.Format.Format_RGB32)
        picture.fill(0x3366FF)
        assert picture.save(str(path), fmt)
        return path

    def scratch_files(self) -> list[Path]:
        return sorted(self.tmp.glob(f"{SCRATCH_PREFIX}*")) if self.tmp.exists() else []

    def dialog(
        self,
        qtbot: QtBot,
        total_pages: int = 4,
        current_page: int = 1,
        **overrides: object,
    ) -> InsertPagesDialog:
        options: dict[str, object] = {
            "max_pages": self.config.max_pages,
            "max_images": self.config.max_images,
            "max_image_bytes": self.config.max_image_bytes,
            "max_image_side_px": self.config.max_image_side_px,
            "max_image_pixels": self.config.max_image_pixels,
        }
        options.update(overrides)
        dialog = InsertPagesDialog(
            total_pages,
            current_page,
            pdf_engine=self.engine,
            validate_pdf=self.validator.execute,
            files=self.files,
            pick_pdfs=lambda: list(self.pdfs),
            pick_images=lambda: list(self.images),
            read_clipboard_mime=lambda: self.mime,
            **options,  # type: ignore[arg-type]
        )
        qtbot.addWidget(dialog)
        return dialog


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def rows(dialog: InsertPagesDialog) -> list[str]:
    """Texto completo de cada tarjeta: nombre · tipo · páginas · posición."""
    return [dialog.list_widget.item(i).toolTip() for i in range(dialog.list_widget.count())]


def names(dialog: InsertPagesDialog) -> list[str]:
    return [dialog.list_widget.item(i).text() for i in range(dialog.list_widget.count())]


END = InsertPlacement.END


def add_pdfs(env: Env, dialog: InsertPagesDialog, *paths: Path) -> None:
    env.pdfs = list(paths)
    dialog.add_pdf_button.click()


def add_images(env: Env, dialog: InsertPagesDialog, *paths: Path) -> None:
    env.images = list(paths)
    dialog.add_images_button.click()


def png_mime(width: int, height: int) -> QMimeData:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(0xCC3333)
    mime = QMimeData()
    mime.setImageData(image)
    return mime


def accepted(dialog: InsertPagesDialog) -> bool:
    dialog.insert_button.click()
    return dialog.result() == QDialog.DialogCode.Accepted.value


# -- 1. posición ------------------------------------------------------------------------------


def test_the_four_positions_and_the_reference_spinbox(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=6, current_page=4)
    assert (dialog.page_spin.minimum(), dialog.page_spin.maximum(), dialog.page_spin.value()) == (1, 6, 4)
    expected = {
        dialog.beginning_radio: (InsertPlacement.BEGINNING, None, False),
        dialog.before_radio: (InsertPlacement.BEFORE_PAGE, 4, True),
        dialog.after_radio: (InsertPlacement.AFTER_PAGE, 4, True),
        dialog.end_radio: (InsertPlacement.END, None, False),
    }
    for radio, (placement, reference, spin_enabled) in expected.items():
        radio.setChecked(True)
        assert dialog.placement() is placement
        assert dialog.reference_page() == reference
        assert dialog.page_spin.isEnabled() is spin_enabled
    assert dialog.end_radio.text() == TEXT.END and dialog.before_radio.text() == TEXT.BEFORE


@pytest.mark.parametrize(("current", "shown"), [(0, 1), (-5, 1), (99, 6), (3, 3)])
def test_the_current_page_is_clamped_into_the_document(
    env: Env, qtbot: QtBot, current: int, shown: int
) -> None:
    assert env.dialog(qtbot, total_pages=6, current_page=current).page_spin.value() == shown


def test_the_position_reaches_the_choice(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=6, current_page=2)
    add_images(env, dialog, env.image("a.png"))
    dialog.after_radio.setChecked(True)
    dialog.page_spin.setValue(5)
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert (choice.placement, choice.reference_page) == (InsertPlacement.AFTER_PAGE, 5)


def test_a_dialog_without_pages_is_a_programming_error(env: Env, qtbot: QtBot) -> None:
    with pytest.raises(ValueError):
        env.dialog(qtbot, total_pages=0)


# -- 2. PDF externos y selección de páginas ----------------------------------------------------


def test_an_external_pdf_enters_with_all_its_pages(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    external = env.pdf("informe.pdf", 5)
    add_pdfs(env, dialog, external)
    assert rows(dialog) == ["informe.pdf · PDF · Todas (5 págs.) · Al final"]
    assert dialog.summary_label.text() == "Se insertarán 5 páginas nuevas. El PDF quedará con 9 páginas."
    assert dialog.message_label.text() == ""
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert choice.items == (InsertPdfSource(external, placement=END),) and choice.scratch_temps == ()


def test_the_pages_of_a_pdf_can_be_chosen_with_a_typed_range(
    env: Env, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_exec(self: PdfPagesDialog) -> int:
        self.custom_radio.setChecked(True)
        self.range_edit.setText("2-3")
        self.accept()
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(PdfPagesDialog, "exec", fake_exec)
    dialog = env.dialog(qtbot)
    external = env.pdf("informe.pdf", 5)
    add_pdfs(env, dialog, external)
    dialog.list_widget.setCurrentRow(0)
    dialog.pages_button.click()
    assert rows(dialog) == ["informe.pdf · PDF · Páginas: 2-3 (2 págs.) · Al final"]
    assert dialog.summary_label.text() == "Se insertarán 2 páginas nuevas. El PDF quedará con 6 páginas."
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None and choice.items == (InsertPdfSource(external, pages=(1, 2), placement=END),)


def test_the_pages_of_a_pdf_can_be_chosen_with_the_visual_picker(
    env: Env, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_exec(self: PdfPagesDialog) -> int:
        self.custom_radio.setChecked(True)
        self.page_picker.set_selected_pages([4, 0, 2])  # el selector reúne las páginas en su orden
        self.page_picker.selection_changed.emit()
        assert self.range_edit.text() == "1, 3, 5"  # el campo y las miniaturas van a la par
        self.accept()
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(PdfPagesDialog, "exec", fake_exec)
    dialog = env.dialog(qtbot)
    external = env.pdf("informe.pdf", 5)
    add_pdfs(env, dialog, external)
    dialog.list_widget.itemDoubleClicked.emit(dialog.list_widget.item(0))  # doble clic
    assert rows(dialog) == ["informe.pdf · PDF · Páginas: 1, 3, 5 (3 págs.) · Al final"]
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None and choice.items == (InsertPdfSource(external, pages=(0, 2, 4), placement=END),)


def test_choosing_every_page_goes_back_to_all_and_a_cancelled_subdialog_changes_nothing(
    env: Env, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = env.dialog(qtbot)
    add_pdfs(env, dialog, env.pdf("informe.pdf", 3))
    dialog.list_widget.setCurrentRow(0)

    def every_page(self: PdfPagesDialog) -> int:
        self.custom_radio.setChecked(True)
        self.range_edit.setText("1-3")
        self.accept()
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(PdfPagesDialog, "exec", every_page)
    dialog.pages_button.click()
    assert rows(dialog) == ["informe.pdf · PDF · Todas (3 págs.) · Al final"]

    monkeypatch.setattr(PdfPagesDialog, "exec", lambda self: int(QDialog.DialogCode.Rejected.value))
    dialog.pages_button.click()
    assert rows(dialog) == ["informe.pdf · PDF · Todas (3 págs.) · Al final"]


def test_the_pages_subdialog_validates_its_own_input(env: Env, qtbot: QtBot) -> None:
    external = env.pdf("informe.pdf", 3)
    sub = PdfPagesDialog("informe.pdf", 3, None, engine=env.engine, source=external)
    qtbot.addWidget(sub)
    assert sub.all_radio.isChecked()
    assert sub.range_edit.isEnabled() and sub.page_picker.isEnabled()  # siempre se pueden usar
    assert sub.selected_pages() is None
    sub.custom_radio.setChecked(True)
    sub.accept()
    assert sub.error_label.text() == TEXT.PAGES_EMPTY and sub.result() == 0
    sub.range_edit.setText("9")
    sub.accept()
    assert "3 páginas" in sub.error_label.text() and sub.result() == 0
    sub.range_edit.setText("2")
    sub.accept()
    assert sub.selected_pages() == (1,) and sub.result() == QDialog.DialogCode.Accepted.value


def test_the_pages_button_only_works_on_pdf_rows(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    add_images(env, dialog, env.image("a.png"))
    add_pdfs(env, dialog, env.pdf("b.pdf", 2))
    dialog.list_widget.setCurrentRow(0)
    assert not dialog.pages_button.isEnabled()
    dialog.list_widget.setCurrentRow(1)
    assert dialog.pages_button.isEnabled()


# -- 3. PDF cifrados --------------------------------------------------------------------------


def owner_only_pdf(path: Path) -> Path:
    import pymupdf

    plain = make_text_pdf(path.with_name("_base_" + path.name), 2)
    with pymupdf.open(str(plain)) as doc:
        doc.save(
            str(path),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="solo-propietario",
            user_pw="",
            permissions=pymupdf.PDF_PERM_PRINT,
        )
    plain.unlink()
    return path


def test_an_encrypted_pdf_is_refused_with_the_catalog_message(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 2)
    add_pdfs(env, dialog, locked)
    assert rows(dialog) == []
    assert dialog.message_label.text() == CATALOG.message_for(EncryptedInsertNotAllowedError("cifrado.pdf"))
    assert "Quitar contraseña" in dialog.message_label.text()
    assert not dialog.insert_button.isEnabled()


def test_a_pdf_unlocked_in_the_session_is_still_refused(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 2)
    assert env.engine.authenticate(locked, Password(SECRET))
    assert env.validator.execute(locked).page_count == 2  # la sesión sí lo abre
    add_pdfs(env, dialog, locked)
    assert rows(dialog) == []
    assert "cifrado.pdf" in dialog.message_label.text() and "Quitar contraseña" in dialog.message_label.text()


def test_a_pdf_with_permissions_only_is_refused(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    restricted = owner_only_pdf(env.work / "restringido.pdf")
    add_pdfs(env, dialog, restricted)
    assert rows(dialog) == []
    assert dialog.message_label.text() == CATALOG.message_for(EncryptedInsertNotAllowedError("restringido.pdf"))


def test_uses_encryption_alone_is_enough_to_refuse_a_pdf(env: Env, qtbot: QtBot) -> None:
    info = PdfInfo(2, False, False, True, uses_encryption=True)
    dialog = InsertPagesDialog(
        4,
        1,
        max_pages=100,
        max_images=10,
        max_image_bytes=10**6,
        max_image_side_px=1000,
        max_image_pixels=10**6,
        pdf_engine=env.engine,
        validate_pdf=lambda path: info,
        files=env.files,
        pick_pdfs=lambda: [env.work / "x.pdf"],
    )
    qtbot.addWidget(dialog)
    dialog.add_pdf_button.click()
    assert rows(dialog) == [] and "x.pdf" in dialog.message_label.text()


def test_a_damaged_pdf_shows_its_own_message_and_good_ones_still_enter(env: Env, qtbot: QtBot) -> None:
    from tests.support.pdf_factory import make_damaged_pdf

    dialog = env.dialog(qtbot)
    good = env.pdf("bueno.pdf", 2)
    bad = make_damaged_pdf(env.work / "roto.pdf")
    add_pdfs(env, dialog, bad, good)
    assert rows(dialog) == ["bueno.pdf · PDF · Todas (2 págs.) · Al final"]
    assert "roto.pdf" in dialog.message_label.text()


# -- 4. imágenes, orden y quitar ------------------------------------------------------------------


def test_images_can_be_reordered_and_removed(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    first, second, third = (env.image(f"{n}.png") for n in ("uno", "dos", "tres"))
    external = env.pdf("doc.pdf", 2)
    add_images(env, dialog, first, second, third)
    add_pdfs(env, dialog, external)
    assert [r.split(" · ")[0] for r in rows(dialog)] == ["uno.png", "dos.png", "tres.png", "doc.pdf"]
    assert rows(dialog)[0] == "uno.png · Imagen · 1 pág. · Al final"

    dialog.list_widget.setCurrentRow(3)
    assert not dialog.down_button.isEnabled() and dialog.up_button.isEnabled()
    dialog.up_button.click()  # doc.pdf pasa delante de tres.png
    dialog.up_button.click()  # y delante de dos.png
    dialog.list_widget.setCurrentRow(0)
    assert not dialog.up_button.isEnabled()
    dialog.down_button.click()  # uno.png baja detrás de doc.pdf
    assert dialog.list_widget.currentRow() == 1
    assert [r.split(" · ")[0] for r in rows(dialog)] == ["doc.pdf", "uno.png", "dos.png", "tres.png"]
    dialog.list_widget.setCurrentRow(2)
    dialog.remove_button.click()  # fuera dos.png
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert choice.items == (
        InsertPdfSource(external, placement=END),
        InsertImageSource(first, placement=END),
        InsertImageSource(third, placement=END),
    )


def test_clear_empties_the_list_and_disables_inserting(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    add_images(env, dialog, env.image("a.png"), env.image("b.png"))
    assert dialog.insert_button.isEnabled() and dialog.clear_button.isEnabled()
    dialog.clear_button.click()
    assert rows(dialog) == [] and not dialog.insert_button.isEnabled()
    assert dialog.summary_label.text() == TEXT.SUMMARY_NONE
    dialog.accept()  # sin nada que insertar no se acepta
    assert dialog.message_label.text() == CATALOG.message_for(NoPagesSelectedError())
    assert dialog.choice() is None


def test_a_missing_or_oversized_image_file_is_refused(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, max_image_bytes=200)
    big = env.work / "grande.png"
    big.write_bytes(b"x" * 500)
    add_images(env, dialog, env.work / "no existe.png", big, env.image("chica.png", (4, 4)))
    assert [r.split(" · ")[0] for r in rows(dialog)] == ["chica.png"]
    message = dialog.message_label.text()
    assert "no existe.png" in message and "grande.png" in message


# -- 5 y 6. capturas pegadas y limpieza -------------------------------------------------------------


def test_a_pasted_capture_becomes_a_png_temp_and_is_handed_over_on_accept(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    env.mime = png_mime(40, 30)
    dialog.paste_button.click()
    assert rows(dialog) == ["Captura del portapapeles #1 · Imagen · 1 pág. · Al final"]
    (temp_file,) = env.scratch_files()
    loaded = QImage(str(temp_file))
    assert not loaded.isNull() and (loaded.width(), loaded.height()) == (40, 30)
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert choice.items == (InsertImageSource(temp_file, placement=END),)
    assert [temp.path for temp in choice.scratch_temps] == [temp_file]
    assert temp_file.exists()  # el diálogo no lo borra: lo limpia quien recibe la elección
    for temp in choice.scratch_temps:
        temp.__exit__(None, None, None)
    assert not temp_file.exists()


def test_two_captures_are_numbered_in_order(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    env.mime = png_mime(10, 10)
    dialog.paste_button.click()
    dialog.paste_button.click()
    assert [r.split(" · ")[0] for r in rows(dialog)] == [
        "Captura del portapapeles #1",
        "Captura del portapapeles #2",
    ]
    assert len(env.scratch_files()) == 2


def test_removing_a_capture_deletes_its_temp_file(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    env.mime = png_mime(10, 10)
    dialog.paste_button.click()
    assert len(env.scratch_files()) == 1
    dialog.list_widget.setCurrentRow(0)
    dialog.remove_button.click()
    assert env.scratch_files() == [] and rows(dialog) == []


def test_clearing_the_list_deletes_every_capture_temp(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    env.mime = png_mime(10, 10)
    dialog.paste_button.click()
    dialog.paste_button.click()
    dialog.clear_button.click()
    assert env.scratch_files() == []


def test_cancelling_the_dialog_deletes_the_capture_temp_files(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    env.mime = png_mime(10, 10)
    dialog.paste_button.click()
    assert len(env.scratch_files()) == 1
    dialog.cancel_button.click()
    assert env.scratch_files() == [] and dialog.choice() is None


def test_closing_the_dialog_with_the_window_button_also_cleans_up(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    env.mime = png_mime(10, 10)
    dialog.show()
    dialog.paste_button.click()
    dialog.close()
    assert env.scratch_files() == []


# -- 7. capturas que superan los límites ----------------------------------------------------------


@pytest.mark.parametrize(
    ("limits", "size"),
    [
        ({"max_image_side_px": 50}, (100, 10)),
        ({"max_image_side_px": 50}, (10, 100)),
        ({"max_image_pixels": 300}, (20, 20)),
        ({"max_image_bytes": 30}, (40, 40)),
    ],
)
def test_a_capture_over_a_limit_is_refused_without_creating_a_file(
    env: Env, qtbot: QtBot, limits: dict[str, int], size: tuple[int, int]
) -> None:
    dialog = env.dialog(qtbot, **limits)
    env.mime = png_mime(*size)
    dialog.paste_button.click()
    assert rows(dialog) == [] and env.scratch_files() == []
    assert dialog.message_label.text() != ""
    assert dialog.insert_button.isEnabled() is False


def test_a_capture_exactly_at_the_limits_is_accepted(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, max_image_side_px=20, max_image_pixels=400)
    env.mime = png_mime(20, 20)
    dialog.paste_button.click()
    assert len(rows(dialog)) == 1 and len(env.scratch_files()) == 1


def test_an_empty_or_unreadable_clipboard_shows_a_notice_and_keeps_the_dialog(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    env.mime = None
    dialog.paste_button.click()
    assert dialog.message_label.text() == TEXT.CLIPBOARD_EMPTY
    env.mime = QMimeData()
    dialog.message_label.clear()
    dialog.paste_button.click()
    assert dialog.message_label.text() == TEXT.CLIPBOARD_EMPTY
    text_only = QMimeData()
    text_only.setText("hola")
    env.mime = text_only
    dialog.paste_button.click()
    assert dialog.message_label.text() == TEXT.CLIPBOARD_EMPTY
    assert rows(dialog) == [] and dialog.result() == 0 and env.scratch_files() == []


def test_a_null_image_in_the_clipboard_is_reported(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    mime = QMimeData()
    mime.setImageData(QImage())
    env.mime = mime
    dialog.paste_button.click()
    assert rows(dialog) == [] and env.scratch_files() == []
    assert dialog.message_label.text() in (TEXT.CLIPBOARD_BAD_IMAGE, TEXT.CLIPBOARD_EMPTY)


def test_the_paste_shortcut_pastes_unless_a_text_field_has_the_focus(
    env: Env, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = env.dialog(qtbot)
    env.mime = png_mime(10, 10)
    focused: list[QWidget] = [dialog.page_spin]
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: focused[0]))
    dialog._paste_shortcut.activated.emit()  # el foco está en el campo de página
    assert rows(dialog) == [] and env.scratch_files() == []
    focused[0] = dialog.page_spin.lineEdit()
    dialog._paste_shortcut.activated.emit()
    assert rows(dialog) == []
    focused[0] = dialog.list_widget
    dialog._paste_shortcut.activated.emit()
    assert len(rows(dialog)) == 1


def test_the_paste_shortcut_is_ctrl_v(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    assert dialog._paste_shortcut.key() == QKeySequence(QKeySequence.StandardKey.Paste)
    assert "Ctrl+V" in dialog.paste_button.text()

# -- 8. archivos copiados -----------------------------------------------------------------------------


def test_pasted_files_are_classified_and_the_rest_refused(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    pdf = env.pdf("copiado.pdf", 3)
    png = env.image("foto.png")
    jpg = env.image("foto.jpg", fmt="JPG")
    txt = env.work / "notas.txt"
    txt.write_text("hola", encoding="utf-8")
    exe = env.work / "programa.exe"
    exe.write_bytes(b"MZ")
    mime = QMimeData()
    mime.setUrls(
        [
            QUrl.fromLocalFile(str(pdf)),
            QUrl.fromLocalFile(str(png)),
            QUrl.fromLocalFile(r"\\servidor\recurso\remoto.pdf"),
            QUrl.fromLocalFile(str(txt)),
            QUrl.fromLocalFile(str(exe)),
            QUrl.fromLocalFile(str(jpg)),
            QUrl("https://ejemplo.invalid/a.pdf"),
        ]
    )
    env.mime = mime
    dialog.paste_button.click()
    assert [r.split(" · ")[0] for r in rows(dialog)] == ["copiado.pdf", "foto.png", "foto.jpg"]
    message = dialog.message_label.text()
    assert "remoto.pdf" in message and "carpeta de red" in message
    assert "notas.txt" in message and "programa.exe" in message
    assert env.scratch_files() == []  # los archivos copiados no generan temporales
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert choice.items == (
        InsertPdfSource(pdf, placement=END),
        InsertImageSource(png, placement=END),
        InsertImageSource(jpg, placement=END),
    )
    assert choice.scratch_temps == ()


def test_a_pasted_encrypted_pdf_is_refused_too(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 1)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(locked))])
    env.mime = mime
    dialog.paste_button.click()
    assert rows(dialog) == []
    assert dialog.message_label.text() == CATALOG.message_for(EncryptedInsertNotAllowedError("cifrado.pdf"))


# -- 9. límites al insertar ----------------------------------------------------------------------------


def test_more_images_than_allowed_blocks_the_insert_and_says_why(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, max_images=2)
    add_images(env, dialog, *(env.image(f"{n}.png") for n in "abc"))
    expected = CATALOG.message_for(InvalidImageCountError(3, 1, 2))
    assert dialog.message_label.text() == expected  # aviso en línea
    dialog.message_label.clear()
    assert not accepted(dialog)
    assert dialog.result() == 0 and dialog.choice() is None
    assert dialog.message_label.text() == expected
    dialog.list_widget.setCurrentRow(2)
    dialog.remove_button.click()
    assert dialog.message_label.text() == ""
    assert accepted(dialog)


def test_pasted_captures_count_as_images_for_the_limit(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, max_images=1)
    env.mime = png_mime(10, 10)
    dialog.paste_button.click()
    dialog.paste_button.click()
    assert not accepted(dialog)
    assert dialog.message_label.text() == CATALOG.message_for(InvalidImageCountError(2, 1, 1))
    dialog.cancel_button.click()
    assert env.scratch_files() == []


def test_a_result_over_the_page_limit_blocks_the_insert(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=4, max_pages=6)
    external = env.pdf("largo.pdf", 3)  # 4 + 3 = 7 > 6
    add_pdfs(env, dialog, external)
    expected = CATALOG.message_for(LimitExceededError("", "pages", 6))
    assert "6 páginas" in expected
    assert dialog.message_label.text() == expected
    assert not accepted(dialog) and dialog.choice() is None
    assert dialog.message_label.text() == expected


def test_choosing_fewer_pages_brings_the_result_back_under_the_limit(
    env: Env, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    def two_pages(self: PdfPagesDialog) -> int:
        self.custom_radio.setChecked(True)
        self.range_edit.setText("1-2")
        self.accept()
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(PdfPagesDialog, "exec", two_pages)
    dialog = env.dialog(qtbot, total_pages=4, max_pages=6)
    add_pdfs(env, dialog, env.pdf("largo.pdf", 3))
    assert dialog.message_label.text() != ""
    dialog.pages_button.click()
    assert dialog.message_label.text() == ""
    assert accepted(dialog)


def test_the_exact_page_limit_is_accepted(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=4, max_pages=7)
    add_pdfs(env, dialog, env.pdf("largo.pdf", 3))
    assert dialog.message_label.text() == ""
    assert accepted(dialog)


# -- tarjetas con miniaturas reales ---------------------------------------------------------------------


def has_real_thumbnail(dialog: InsertPagesDialog, row: int) -> bool:
    """La tarjeta ya no lleva el marcador gris: su miniatura es distinta."""
    icon = dialog.list_widget.item(row).icon()
    placeholder = dialog._placeholder.pixmap(112, 96).toImage()
    return not icon.isNull() and icon.pixmap(112, 96).toImage() != placeholder


def test_pdfs_images_and_captures_get_real_thumbnails(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    add_pdfs(env, dialog, env.pdf("informe.pdf", 3))
    add_images(env, dialog, env.image("foto.png", (80, 60)))
    env.mime = png_mime(40, 30)
    dialog.paste_button.click()
    assert len(rows(dialog)) == 3
    assert dialog.wait_for_thumbnails()
    assert dialog.loaded_thumbnails() == 3
    assert all(has_real_thumbnail(dialog, row) for row in range(3))


def test_the_thumbnail_follows_the_first_chosen_page_of_a_pdf(
    env: Env, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = env.dialog(qtbot)
    external = env.pdf("informe.pdf", 4)
    add_pdfs(env, dialog, external)
    dialog.wait_for_thumbnails()
    (entry,) = dialog._entries
    assert entry.thumb_key == (str(external), 0)
    first = dialog.list_widget.item(0).icon().pixmap(112, 96).toImage()

    def pages_three_and_four(self: PdfPagesDialog) -> int:
        self.custom_radio.setChecked(True)
        self.range_edit.setText("3-4")
        self.accept()
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(PdfPagesDialog, "exec", pages_three_and_four)
    dialog.list_widget.setCurrentRow(0)
    dialog.pages_button.click()
    dialog.wait_for_thumbnails()
    assert entry.thumb_key == (str(external), 2)  # se pidió la miniatura de la página 3
    assert has_real_thumbnail(dialog, 0) and dialog.loaded_thumbnails() == 1
    assert first.size().isValid()


def test_thumbnails_are_prepared_off_the_ui_thread_with_images_only(env: Env, qtbot: QtBot) -> None:
    import threading

    seen: list[tuple[bool, type]] = []
    real = InsertPagesDialog._load_image

    def spy(self: InsertPagesDialog, kind: object, path: Path, page: int) -> object:
        image = real(self, kind, path, page)  # type: ignore[arg-type]
        seen.append((threading.current_thread() is threading.main_thread(), type(image)))
        return image

    InsertPagesDialog._load_image = spy  # type: ignore[method-assign]
    try:
        dialog = env.dialog(qtbot)
        add_pdfs(env, dialog, env.pdf("informe.pdf", 2))
        add_images(env, dialog, env.image("foto.png"))
        dialog.wait_for_thumbnails()
    finally:
        InsertPagesDialog._load_image = real  # type: ignore[method-assign]
    assert len(seen) == 2 and all(not main for main, _kind in seen)
    assert all(kind is QImage for _main, kind in seen)  # nunca QPixmap ni QIcon fuera de la interfaz


def test_closing_the_dialog_waits_for_the_thumbnails(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    add_pdfs(env, dialog, env.pdf("a.pdf", 2), env.pdf("b.pdf", 2))
    dialog.cancel_button.click()
    assert dialog._pool.activeThreadCount() == 0


def test_the_placeholder_follows_the_theme(env: Env, qtbot: QtBot) -> None:
    from domain.theme import resolve_theme_tokens
    from domain.config import AppearanceConfig
    from ui.styles.loader import apply_theme

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    dialog = env.dialog(qtbot)
    light = dialog._placeholder.pixmap(112, 96).toImage().pixelColor(5, 5).name()
    try:
        apply_theme(app, tokens=resolve_theme_tokens(AppearanceConfig(theme_mode="dark")))
        dialog.changeEvent(QEvent(QEvent.Type.StyleChange))
        dark = dialog._placeholder.pixmap(112, 96).toImage().pixelColor(5, 5).name()
    finally:
        app.setStyleSheet("")
    assert dark != light


# -- arrastrar y soltar ------------------------------------------------------------------------------------


def send_drop(widget: QWidget, mime: QMimeData) -> bool:
    enter = QDragEnterEvent(QPointF(QPoint(8, 8)), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, enter)
    accepted_enter = enter.isAccepted()
    QApplication.sendEvent(
        widget,
        QDropEvent(QPointF(8, 8), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier),
    )
    return accepted_enter


def urls_mime(*paths: str) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path) for path in paths])
    return mime


def test_dropping_files_from_the_explorer_adds_pdfs_and_images(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    dialog.show()
    pdf, png = env.pdf("arrastrado.pdf", 2), env.image("foto.png")
    assert send_drop(dialog.list_widget, urls_mime(str(pdf), str(png)))
    assert [r.split(" · ")[0] for r in rows(dialog)] == ["arrastrado.pdf", "foto.png"]
    assert dialog.message_label.text() == ""
    assert env.scratch_files() == []


def test_dropping_on_the_dialog_itself_also_adds_files(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    dialog.show()
    assert send_drop(dialog, urls_mime(str(env.pdf("suelto.pdf", 1))))
    assert [r.split(" · ")[0] for r in rows(dialog)] == ["suelto.pdf"]


def test_dropping_refuses_network_paths_encrypted_pdfs_and_other_extensions(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    dialog.show()
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 1)
    txt = env.work / "notas.txt"
    txt.write_text("hola", encoding="utf-8")
    exe = env.work / "programa.exe"
    exe.write_bytes(b"MZ")
    mime = urls_mime(r"\\servidor\recurso\remoto.pdf", str(locked), str(txt), str(exe))
    assert send_drop(dialog.list_widget, mime)
    assert rows(dialog) == []
    message = dialog.message_label.text()
    assert "remoto.pdf" in message and "carpeta de red" in message
    assert CATALOG.message_for(EncryptedInsertNotAllowedError("cifrado.pdf")) in message
    assert "notas.txt" in message and "programa.exe" in message


def test_a_drop_without_files_is_ignored(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    dialog.show()
    text_only = QMimeData()
    text_only.setText("hola")
    assert not send_drop(dialog.list_widget, text_only)
    assert rows(dialog) == []


def drag_card(dialog: InsertPagesDialog, from_row: int, to_row: int, *, after: bool = True) -> None:
    """Arrastra la tarjeta ``from_row`` hasta donde cae la tarjeta ``to_row`` (como al soltar)."""
    widget = dialog.list_widget
    widget.setCurrentRow(from_row)
    widget._drag_rows = [from_row]
    rect = widget.visualItemRect(widget.item(to_row))
    shift = rect.width() // 3 if after else -(rect.width() // 3)
    widget.drop_selection_at(rect.center() + QPoint(shift, 0))


def test_reordering_cards_by_dragging_keeps_the_entries_in_sync(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    dialog.resize(900, 700)
    dialog.show()
    images = [env.image(f"{n}.png") for n in ("a", "b", "c", "d")]
    add_images(env, dialog, *images)
    assert names(dialog) == ["a.png", "b.png", "c.png", "d.png"]
    drag_card(dialog, 0, 2)  # a.png va detrás de c.png
    assert names(dialog) == ["b.png", "c.png", "a.png", "d.png"]
    assert [e.name for e in dialog._entries] == names(dialog)
    drag_card(dialog, 3, 0, after=False)  # d.png va delante de todo
    assert [e.name for e in dialog._entries] == names(dialog) == ["d.png", "b.png", "c.png", "a.png"]
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert [Path(i.path).name for i in choice.items] == ["d.png", "b.png", "c.png", "a.png"]


def test_the_move_buttons_keep_working_after_dragging(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    dialog.resize(900, 700)
    dialog.show()
    add_images(env, dialog, *(env.image(f"{n}.png") for n in "abc"))
    drag_card(dialog, 0, 2)
    assert names(dialog) == ["b.png", "c.png", "a.png"]
    dialog.list_widget.setCurrentRow(2)
    dialog.up_button.click()
    assert names(dialog) == ["b.png", "a.png", "c.png"]
    assert [e.name for e in dialog._entries] == names(dialog)
    assert dialog.list_widget.currentRow() == 1


def test_the_delete_key_removes_the_card_and_its_capture_file(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    env.mime = png_mime(10, 10)
    dialog.paste_button.click()
    assert len(env.scratch_files()) == 1
    dialog.list_widget.setCurrentRow(0)
    dialog.list_widget.remove_selected()
    assert rows(dialog) == [] and dialog._entries == [] and env.scratch_files() == []


# -- posición por tarjeta ----------------------------------------------------------------------------------


def test_each_card_keeps_its_own_position(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=6)
    first, second = env.pdf("uno.pdf", 2), env.pdf("dos.pdf", 1)
    add_pdfs(env, dialog, first)
    dialog.after_radio.setChecked(True)
    dialog.page_spin.setValue(2)  # la tarjeta elegida: «Después de pág. 2»
    add_pdfs(env, dialog, second)  # nace con la posición que muestra el selector
    assert dialog._entries[1].placement is InsertPlacement.AFTER_PAGE and dialog._entries[1].reference_page == 2
    dialog.page_spin.setValue(4)  # y ahora cambia solo la segunda
    assert [(e.placement, e.reference_page) for e in dialog._entries] == [
        (InsertPlacement.AFTER_PAGE, 2),
        (InsertPlacement.AFTER_PAGE, 4),
    ]
    assert rows(dialog) == [
        "uno.pdf · PDF · Todas (2 págs.) · Después de pág. 2",
        "dos.pdf · PDF · Todas (1 pág.) · Después de pág. 4",
    ]
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert choice.items == (
        InsertPdfSource(first, placement=InsertPlacement.AFTER_PAGE, reference_page=2),
        InsertPdfSource(second, placement=InsertPlacement.AFTER_PAGE, reference_page=4),
    )


def test_choosing_a_card_shows_its_position_in_the_selector(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=6)
    add_pdfs(env, dialog, env.pdf("uno.pdf", 1), env.pdf("dos.pdf", 1), env.pdf("tres.pdf", 1))
    dialog.list_widget.setCurrentRow(0)
    dialog.beginning_radio.setChecked(True)
    dialog.list_widget.setCurrentRow(1)
    dialog.before_radio.setChecked(True)
    dialog.page_spin.setValue(5)
    dialog.list_widget.setCurrentRow(2)
    assert dialog.end_radio.isChecked() and not dialog.page_spin.isEnabled()
    dialog.list_widget.setCurrentRow(0)
    assert dialog.beginning_radio.isChecked()
    dialog.list_widget.setCurrentRow(1)
    assert dialog.before_radio.isChecked() and dialog.page_spin.value() == 5 and dialog.page_spin.isEnabled()
    assert dialog._entries[0].placement is InsertPlacement.BEGINNING  # seleccionar no cambia nada
    assert dialog._entries[2].placement is END
    assert "Antes de pág. 5" in rows(dialog)[1] and "Al principio" in rows(dialog)[0]


def test_apply_to_all_copies_the_current_position_to_every_card(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=6)
    assert not dialog.apply_all_button.isEnabled()
    add_pdfs(env, dialog, env.pdf("uno.pdf", 1))
    assert not dialog.apply_all_button.isEnabled()  # hace falta al menos 2
    add_images(env, dialog, env.image("a.png"), env.image("b.png"))
    assert dialog.apply_all_button.isEnabled()
    dialog.list_widget.setCurrentRow(0)
    dialog.before_radio.setChecked(True)
    dialog.page_spin.setValue(3)
    assert [e.placement for e in dialog._entries] == [InsertPlacement.BEFORE_PAGE, END, END]
    dialog.apply_all_button.click()
    assert {(e.placement, e.reference_page) for e in dialog._entries} == {(InsertPlacement.BEFORE_PAGE, 3)}
    assert all("Antes de pág. 3" in row for row in rows(dialog))
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert {(i.placement, i.reference_page) for i in choice.items} == {(InsertPlacement.BEFORE_PAGE, 3)}


def test_an_invalid_position_of_one_card_blocks_the_insert(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=6, max_pages=7)
    add_pdfs(env, dialog, env.pdf("uno.pdf", 1), env.pdf("dos.pdf", 3))  # 6 + 1 + 3 = 10 > 7
    assert "7 páginas" in dialog.message_label.text()
    assert not accepted(dialog) and dialog.choice() is None


def test_the_new_choice_still_carries_the_selector_position(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot, total_pages=6, current_page=3)
    add_images(env, dialog, env.image("a.png"))
    dialog.before_radio.setChecked(True)
    assert accepted(dialog)
    choice = dialog.choice()
    assert choice is not None
    assert (choice.placement, choice.reference_page) == (InsertPlacement.BEFORE_PAGE, 3)


# -- PdfPagesDialog: selección directa ----------------------------------------------------------------------


def test_clicking_a_thumbnail_switches_to_only_these_pages(env: Env, qtbot: QtBot) -> None:
    external = env.pdf("informe.pdf", 4)
    sub = PdfPagesDialog("informe.pdf", 4, None, engine=env.engine, source=external)
    qtbot.addWidget(sub)
    sub.show()
    assert sub.all_radio.isChecked() and sub.page_picker.isEnabled()
    grid = sub.page_picker.grid
    item = grid.item(2)
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, grid.visualItemRect(item).center())
    assert sub.custom_radio.isChecked()
    assert sub.range_edit.text() == "3"
    sub.accept()
    assert sub.selected_pages() == (2,)


@pytest.mark.parametrize("modifier", [Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier])
def test_ctrl_and_shift_clicks_also_switch_to_only_these_pages(
    env: Env, qtbot: QtBot, modifier: Qt.KeyboardModifier
) -> None:
    external = env.pdf("informe.pdf", 4)
    sub = PdfPagesDialog("informe.pdf", 4, None, engine=env.engine, source=external)
    qtbot.addWidget(sub)
    sub.show()
    grid = sub.page_picker.grid
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, modifier, grid.visualItemRect(grid.item(1)).center())
    assert sub.custom_radio.isChecked() and sub.range_edit.text() == "2"


def test_typing_a_range_also_switches_to_only_these_pages(env: Env, qtbot: QtBot) -> None:
    sub = PdfPagesDialog("informe.pdf", 4, None, engine=env.engine, source=env.pdf("informe.pdf", 4))
    qtbot.addWidget(sub)
    sub.show()
    qtbot.keyClicks(sub.range_edit, "2-3")
    assert sub.custom_radio.isChecked()
    sub.accept()
    assert sub.selected_pages() == (1, 2)


def test_going_back_to_all_pages_ignores_the_selection(env: Env, qtbot: QtBot) -> None:
    sub = PdfPagesDialog("informe.pdf", 4, (0, 1), engine=env.engine, source=env.pdf("informe.pdf", 4))
    qtbot.addWidget(sub)
    assert sub.custom_radio.isChecked()
    sub.all_radio.setChecked(True)
    assert sub.selected_pages() is None


# -- singular y plural --------------------------------------------------------------------------------------------


def test_a_one_page_pdf_says_one_page_not_one_pages(env: Env, qtbot: QtBot) -> None:
    dialog = env.dialog(qtbot)
    add_pdfs(env, dialog, env.pdf("hoja.pdf", 1))
    (row,) = rows(dialog)
    assert "1 pág." in row and "1 págs." not in row
    assert row == "hoja.pdf · PDF · Todas (1 pág.) · Al final"
    assert dialog.list_widget.item(0).data(Qt.ItemDataRole.UserRole + 2) == "Todas (1 pág.)"


def test_a_selection_of_one_page_also_says_one_page(
    env: Env, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    def only_second(self: PdfPagesDialog) -> int:
        self.custom_radio.setChecked(True)
        self.range_edit.setText("2")
        self.accept()
        return int(QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(PdfPagesDialog, "exec", only_second)
    dialog = env.dialog(qtbot)
    add_pdfs(env, dialog, env.pdf("largo.pdf", 5))
    dialog.pages_button.click()
    assert rows(dialog) == ["largo.pdf · PDF · Páginas: 2 (1 pág.) · Al final"]
    assert not any("1 págs." in row for row in rows(dialog))


@pytest.mark.parametrize("count", [1, 2, 7])
def test_pages_text_is_correct_for_every_count(env: Env, qtbot: QtBot, count: int) -> None:
    dialog = env.dialog(qtbot)
    add_pdfs(env, dialog, env.pdf("x.pdf", count))
    expected = "Todas (1 pág.)" if count == 1 else f"Todas ({count} págs.)"
    assert dialog.list_widget.item(0).data(Qt.ItemDataRole.UserRole + 2) == expected
