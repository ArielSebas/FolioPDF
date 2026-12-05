"""«Acerca de»: botón «?» del Ribbon, contenido del diálogo y atajos que realmente existen."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import QLabel
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo
from domain.project_links import (
    AUTHOR_HANDLE,
    AUTHOR_NAME,
    COPYRIGHT_LINE,
    REPOSITORY_URL,
    is_allowed_github_url,
)
from ui import strings_es
from ui.dialogs.about_dialog import AboutDialog
from ui.dialogs.shortcuts_dialog import ShortcutsDialog
from ui.main_window import MAX_MIN_WINDOW_WIDTH, MIN_WINDOW_WIDTH, MainWindow


def make(qtbot: QtBot, *, with_document: bool = True) -> MainWindow:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(5, False, False, True),
        pick_pdf=lambda: None,
        show_message=lambda text: None,
        app_version="9.9.9",
    )
    qtbot.addWidget(window)
    window.resize(1000, 700)
    window.show()
    if with_document:
        assert window.open_pdf(Path("a.pdf"))
    return window


def all_label_text(dialog: AboutDialog) -> str:
    return "\n".join(label.text() for label in dialog.findChildren(QLabel))


def test_about_button_is_compact_with_tooltip_and_stays_enabled(qtbot: QtBot) -> None:
    window = make(qtbot)
    button = window.ribbon.about_button
    assert button.text() == "?"
    assert button.toolTip() == "Acerca de FolioPDF"
    assert button.width() <= 32
    window.set_operation_running(True)
    assert button.isEnabled()
    window.set_operation_running(False)
    assert button.isEnabled()


def test_about_button_emits_and_opens_the_dialog(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    window = make(qtbot)
    shown: list[str] = []
    monkeypatch.setattr(AboutDialog, "exec", lambda self: shown.append(self.windowTitle()) or 0)
    with qtbot.waitSignal(window.ribbon.about_requested):
        window.ribbon.about_button.click()
    assert shown == ["Acerca de FolioPDF"]


@pytest.mark.parametrize("index", range(5))
@pytest.mark.parametrize("with_document", [False, True])
def test_about_button_does_not_widen_the_window_nor_clip_the_ribbon(
    qtbot: QtBot, index: int, with_document: bool
) -> None:
    window = make(qtbot, with_document=with_document)
    window.resize(window.minimumSize())
    qtbot.wait(20)
    assert window.minimumWidth() <= MAX_MIN_WINDOW_WIDTH
    assert window.minimumWidth() == MIN_WINDOW_WIDTH  # con la fuente real no sube de 960 px
    window.ribbon.setCurrentIndex(index)
    qtbot.wait(10)
    ribbon = window.ribbon
    feedback, about = ribbon.feedback_button, ribbon.about_button
    shortcuts = ribbon.shortcuts_button
    assert feedback.isVisible() and about.isVisible() and shortcuts.isVisible()
    assert shortcuts.mapTo(window, shortcuts.rect().topRight()).x() < about.mapTo(window, about.rect().topLeft()).x()
    assert feedback.mapTo(window, feedback.rect().topRight()).x() < shortcuts.mapTo(window, shortcuts.rect().topLeft()).x()
    assert feedback.width() >= feedback.minimumSizeHint().width()
    assert feedback.mapTo(window, feedback.rect().topRight()).x() < about.mapTo(window, about.rect().topLeft()).x()
    assert about.mapTo(window, about.rect().topRight()).x() <= window.width()
    leftmost = ribbon.change_pdf_button if with_document else feedback
    tab_bar = ribbon.tabBar()
    assert tab_bar.mapTo(window, tab_bar.rect().topRight()).x() < leftmost.mapTo(window, leftmost.rect().topLeft()).x()
    for tab in range(tab_bar.count()):  # ninguna pestaña queda recortada
        assert tab_bar.tabRect(tab).width() >= tab_bar.tabSizeHint(tab).width()


def test_dialog_shows_version_authorship_license_repository_and_third_parties(
    qtbot: QtBot,
) -> None:
    dialog = AboutDialog("1.2.3", lambda url: True)
    qtbot.addWidget(dialog)
    text = all_label_text(dialog)
    assert "Versión 1.2.3" in text
    assert f"{AUTHOR_NAME} ({AUTHOR_HANDLE})" in text
    assert "Ariel Sebastian Cuenca Paillacho (@ArielSebas)" in text
    assert COPYRIGHT_LINE == "Copyright (C) 2026 Ariel Sebastian Cuenca Paillacho"
    assert COPYRIGHT_LINE in text
    assert "GNU AGPL-3.0" in text
    assert REPOSITORY_URL == "https://github.com/ArielSebas/FolioPDF"
    assert REPOSITORY_URL in text
    for name in ("PySide6", "PyMuPDF", "pdf2docx", "python-docx", "Tesseract"):
        assert name in text
    assert "pdf2docx y python-docx: MIT" in text  # coincide con los metadatos instalados
    # Los atajos ya no se listan aquí: viven en su propio diálogo.
    assert "Ctrl+F" not in text and "Ctrl+O" not in text


def test_listed_shortcuts_are_exactly_the_ones_registered_in_the_window(qtbot: QtBot) -> None:
    window = make(qtbot)
    registered = {shortcut.key().toString() for shortcut in window.findChildren(QShortcut)}
    assert registered == {"Ctrl+O", "Ctrl+P", "Ctrl++", "Ctrl+=", "Ctrl+-", "Ctrl+Shift+N", "Ctrl+F", "F3", "Shift+F3", "Esc"}
    groups = dict(strings_es.Shortcuts.GROUPS)
    listed = [keys for entries in groups.values() for keys, _action in entries]
    # «Ctrl + rueda» y los gestos de miniaturas y de «Unir» no son QShortcut (Supr/Backspace
    # los atiende la lista cuando tiene el foco).
    assert listed == [
        "Ctrl+O",
        "Ctrl+P",
        "Ctrl++  (o Ctrl+=)",
        "Ctrl+-",
        "Ctrl + rueda del ratón",
        "Clic central + mover",
        "Ctrl+Shift+N",
        "Ctrl+F",
        "F3  /  Shift+F3",
        "Esc",
        "Ctrl + clic",
        "Shift + clic",
        "Arrastrar",
        "Ctrl + clic",
        "Shift + clic",
        "Arrastrar desde el fondo",
        "Arrastrar una tarjeta",
        "Supr  /  Backspace",
    ]


def test_about_dialog_is_compact_and_offers_the_shortcuts_dialog(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = AboutDialog("1", lambda url: True)
    qtbot.addWidget(dialog)
    assert dialog.shortcuts_button.text() == "Atajos de teclado"
    assert not hasattr(dialog, "shortcuts_grid")
    shown: list[str] = []
    monkeypatch.setattr(ShortcutsDialog, "exec", lambda self: shown.append(self.windowTitle()) or 0)
    dialog.shortcuts_button.click()
    assert shown == ["Atajos de teclado"]


def test_repository_link_opens_only_the_fixed_github_url(qtbot: QtBot) -> None:
    opened: list[str] = []
    dialog = AboutDialog("1", lambda url: opened.append(url) or True)
    qtbot.addWidget(dialog)
    dialog.repository_label.linkActivated.emit(REPOSITORY_URL)
    assert opened == [REPOSITORY_URL]
    dialog.repository_label.linkActivated.emit("https://evil.example/FolioPDF")
    dialog.repository_label.linkActivated.emit("file:///C:/Windows/System32/calc.exe")
    assert opened == [REPOSITORY_URL]


def test_repository_link_failure_shows_the_address(qtbot: QtBot) -> None:
    dialog = AboutDialog("1", lambda url: False)
    qtbot.addWidget(dialog)
    dialog.repository_label.linkActivated.emit(REPOSITORY_URL)
    assert REPOSITORY_URL in dialog.status_label.text()


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://github.com/ArielSebas/FolioPDF", True),
        ("https://github.com/ArielSebas/FolioPDF/issues/new/choose", True),
        ("http://github.com/ArielSebas/FolioPDF", False),
        ("https://github.com.evil.example/x", False),
        ("https://github.com@evil.example/x", False),
        ("https://evil.example/github.com", False),
        ("https://github.com:8443/x", False),
        ("https://user@github.com/x", False),
        ("https://www.github.com/x", False),
        ("javascript:alert(1)", False),
        ("https://github.com/x y", False),
        ("", False),
    ],
)
def test_only_https_github_com_is_allowed(url: str, allowed: bool) -> None:
    assert is_allowed_github_url(url) is allowed
