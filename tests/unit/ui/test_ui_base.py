"""Base de la interfaz: Qt sin pantalla, catálogo de textos, QSS y adaptadores."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from ui import strings_es
from ui.adapters.qt_clipboard import QtClipboard
from ui.adapters.qt_shell_opener import QtShellOpener
from ui.styles.loader import STYLESHEET_PATH, apply_stylesheet, read_stylesheet


def test_qapp_runs_offscreen(qapp: QApplication) -> None:
    assert qapp.platformName() == "offscreen"


def test_ui_marker_is_applied(request: pytest.FixtureRequest) -> None:
    assert request.node.get_closest_marker("ui") is not None


def test_ribbon_tabs_have_exact_labels_in_order() -> None:
    assert strings_es.Ribbon.TABS == (
        "Inicio / Ver",
        "Unir",
        "Cortar y Organizar",
        "Convertir",
        "Herramientas",
    )


@pytest.mark.parametrize("tool", strings_es.Ribbon.TOOLS, ids=lambda tool: tool.label)
def test_ribbon_tooltips_fit_the_limit(tool: strings_es.ToolText) -> None:
    assert 0 < len(tool.tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_needs_document_tooltip_fits_the_limit() -> None:
    assert len(strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_word_dialog_options_have_exact_labels_and_short_tooltips() -> None:
    text = strings_es.WordDialog
    options = (text.OPTION_OCR, text.OPTION_KEEP, text.FORCE_OCR, text.MARK_ALL, text.UNMARK_ALL)
    assert [option.label for option in options] == [
        "Convertir a texto editable (OCR)",
        "Mantener todas las páginas escaneadas como imagen",
        "Forzar OCR en todas las páginas",
        "Marcar todas",
        "Desmarcar todas",
    ]
    assert text.ADVANCED == "Opciones avanzadas"
    assert all(0 < len(option.tooltip) <= strings_es.OCR_TOOLTIP_MAX_CHARS for option in options)


def test_tooltip_shows_shortcut_only_when_it_exists() -> None:
    assert strings_es.Ribbon.CHANGE_PDF.tooltip_with_shortcut().endswith("(Ctrl+O)")
    assert strings_es.Ribbon.NEXT_PAGE.tooltip_with_shortcut() == strings_es.Ribbon.NEXT_PAGE.tooltip


def test_stylesheet_exists_and_covers_the_main_areas() -> None:
    sheet = read_stylesheet()
    assert STYLESHEET_PATH.is_file()
    for selector in ("#ribbon", "QTabBar::tab", "#confirmationPanel", "#pagePlaceholder"):
        assert selector in sheet


def test_stylesheet_is_applied_and_missing_file_is_tolerated(
    qapp: QApplication, tmp_path: Path
) -> None:
    assert apply_stylesheet(qapp) is True
    assert qapp.styleSheet() != ""
    assert read_stylesheet(tmp_path / "no_existe.qss") == ""
    assert apply_stylesheet(qapp, tmp_path / "no_existe.qss") is False
    qapp.setStyleSheet("")


def test_clipboard_adapter_copies_text(qapp: QApplication) -> None:
    QtClipboard().set_text("hola FolioPDF")
    assert qapp.clipboard().text() == "hola FolioPDF"


def test_shell_opener_rejects_missing_paths(tmp_path: Path) -> None:
    opener = QtShellOpener()
    with pytest.raises(FileNotFoundError):
        opener.open_path(tmp_path / "no_existe.pdf")
    with pytest.raises(FileNotFoundError):
        opener.reveal_in_folder(tmp_path / "no_existe.pdf")


def test_reveal_command_line_keeps_the_switch_outside_the_quotes(tmp_path: Path) -> None:
    from ui.adapters.qt_shell_opener import reveal_command_line

    target = tmp_path / "con espacios.pdf"
    assert reveal_command_line(target) == f'/select,"{target}"'
