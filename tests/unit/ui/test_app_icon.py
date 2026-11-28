"""Ícono oficial: carga desde disco, uso en la ventana principal y en «Acerca de»."""
from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo
from ui import app_icon
from ui.dialogs.about_dialog import AboutDialog
from ui.main_window import MainWindow


def test_app_icon_loads_with_several_sizes() -> None:
    icon = app_icon.load_app_icon()
    assert not icon.isNull()
    sizes = {(size.width(), size.height()) for size in icon.availableSizes()}
    assert (16, 16) in sizes and (256, 256) in sizes


def test_logo_pixmap_is_scaled_and_square(qtbot: QtBot) -> None:
    pixmap = app_icon.load_logo_pixmap(72)
    assert not pixmap.isNull() and pixmap.width() <= 72 and pixmap.height() <= 72


def test_falls_back_to_png_then_to_an_empty_icon(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(app_icon, "ICON_ICO", tmp_path / "no_existe.ico")
    assert not app_icon.load_app_icon().isNull()  # usa el .png
    monkeypatch.setattr(app_icon, "ICON_PNG", tmp_path / "no_existe.png")
    assert app_icon.load_app_icon().isNull()  # sin recursos: no falla
    assert app_icon.load_logo_pixmap(72).isNull()


def test_main_window_and_about_dialog_use_the_icon(qtbot: QtBot) -> None:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(1, False, False, True),
        pick_pdf=lambda: None,
        show_message=lambda text: None,
    )
    qtbot.addWidget(window)
    assert not window.windowIcon().isNull()
    dialog = AboutDialog("1", lambda url: True)
    qtbot.addWidget(dialog)
    assert not dialog.windowIcon().isNull()
    pixmap = dialog.logo_label.pixmap()
    assert pixmap is not None and not pixmap.isNull()

def test_logo_pixmap_is_sharp_on_hidpi_screens(qtbot: QtBot) -> None:
    pixmap = app_icon.load_logo_pixmap(72, 2.0)
    assert pixmap.width() == 144 and pixmap.height() == 144  # píxeles físicos
    assert pixmap.devicePixelRatio() == 2.0  # sigue ocupando 72 px lógicos
    assert app_icon.load_logo_pixmap(72, 0.5).width() == 72  # nunca por debajo de 1


def test_about_dialog_logo_uses_the_device_pixel_ratio(qtbot: QtBot) -> None:
    dialog = AboutDialog("1", lambda url: True)
    qtbot.addWidget(dialog)
    pixmap = dialog.logo_label.pixmap()
    assert pixmap is not None
    assert pixmap.devicePixelRatio() == max(1.0, dialog.devicePixelRatioF())
    assert pixmap.width() == round(72 * pixmap.devicePixelRatio())
