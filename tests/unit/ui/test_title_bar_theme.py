"""Barra de título adaptable: COLORREF, modo oscuro/claro y reaplicación del filtro."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QWidget
from pytestqt.qtbot import QtBot

from ui import windows_titlebar
from ui.windows_titlebar import (
    LightTitleBarFilter,
    TitleBarThemeFilter,
    apply_title_bar,
    colorref_from_hex,
    install_title_bar_theme,
)


@pytest.mark.parametrize(
    ("hex_color", "colorref"),
    [
        ("#FFFFFF", 0x00FFFFFF),
        ("#000000", 0x00000000),
        ("#1A1A1A", 0x001A1A1A),
        ("#FF0000", 0x000000FF),  # rojo: el byte bajo es R
        ("#00FF00", 0x0000FF00),
        ("#0000FF", 0x00FF0000),  # azul: el byte alto es B
        ("#102030", 0x00302010),
        ("#aabbcc", 0x00CCBBAA),
    ],
)
def test_hex_to_colorref(hex_color: str, colorref: int) -> None:
    assert colorref_from_hex(hex_color) == colorref


@pytest.mark.parametrize("bad", ["", "#FFF", "FFFFFF", "#GGGGGG", "#FFFFFF\n", "rgb(1,2,3)"])
def test_invalid_colors_do_not_convert(bad: str) -> None:
    assert colorref_from_hex(bad) is None


def _windows(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(windows_titlebar.sys, "platform", "win32")
    monkeypatch.setattr(windows_titlebar.QGuiApplication, "platformName", staticmethod(lambda: "windows"))
    monkeypatch.setattr(
        windows_titlebar,
        "_set_dwm_attribute",
        lambda hwnd, attribute, value: calls.append((attribute, value)) or attribute == 20,
    )
    return calls


def _shown(qtbot: QtBot, widget: QWidget | None = None) -> QWidget:
    widget = widget or QWidget()
    qtbot.addWidget(widget)
    widget.show()
    return widget


def test_dark_mode_sets_attribute_one_and_theme_colors(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _windows(monkeypatch)
    assert apply_title_bar(_shown(qtbot), dark=True, caption_hex="#0F172A", text_hex="#E2E8F0") is True
    assert calls == [(20, 1), (35, 0x002A170F), (36, 0x00F0E8E2)]


def test_light_mode_sets_attribute_zero(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _windows(monkeypatch)
    assert apply_title_bar(_shown(qtbot), dark=False, caption_hex="#FFFFFF", text_hex="#1A1A1A") is True
    assert calls == [(20, 0), (35, 0x00FFFFFF), (36, 0x001A1A1A)]


def test_colors_are_optional_and_invalid_colors_are_skipped(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _windows(monkeypatch)
    widget = _shown(qtbot)
    assert apply_title_bar(widget, dark=True) is True
    assert calls == [(20, 1)]
    calls.clear()
    assert apply_title_bar(widget, dark=True, caption_hex="malo", text_hex="#E2E8F0") is True
    assert calls == [(20, 1), (36, 0x00F0E8E2)]


def test_legacy_attribute_is_used_when_20_is_rejected(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(windows_titlebar.sys, "platform", "win32")
    monkeypatch.setattr(windows_titlebar.QGuiApplication, "platformName", staticmethod(lambda: "windows"))
    monkeypatch.setattr(
        windows_titlebar, "_set_dwm_attribute", lambda h, a, v: calls.append((a, v)) or a == 19
    )
    assert apply_title_bar(_shown(qtbot), dark=True) is True
    assert calls == [(20, 1), (19, 1)]


def test_apply_title_bar_is_safe_off_windows_and_when_dwm_fails(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    widget = _shown(qtbot)
    assert apply_title_bar(widget, dark=True, caption_hex="#000000") is False  # offscreen
    _windows(monkeypatch)

    def boom(hwnd: int, attribute: int, value: int) -> bool:
        raise OSError("sin dwmapi")

    monkeypatch.setattr(windows_titlebar, "_set_dwm_attribute", boom)
    assert apply_title_bar(widget, dark=True) is False


def test_set_theme_updates_state_and_reapplies_to_open_windows(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, bool, str | None, str | None]] = []

    def fake(widget: QWidget, *, dark: bool, caption_hex: str | None = None, text_hex: str | None = None) -> bool:
        seen.append((type(widget).__name__, dark, caption_hex, text_hex))
        return True

    monkeypatch.setattr(windows_titlebar, "apply_title_bar", fake)
    window, dialog, plain = QMainWindow(), QDialog(), QWidget()
    hidden = QDialog()
    for widget in (window, dialog, plain, hidden):
        qtbot.addWidget(widget)
    for widget in (window, dialog, plain):
        widget.show()
    title_filter = TitleBarThemeFilter(dark=False, caption_hex="#FFFFFF", text_hex="#1A1A1A")
    title_filter.set_theme(dark=True, caption_hex="#0F172A", text_hex="#E2E8F0")
    assert sorted(seen) == [
        ("QDialog", True, "#0F172A", "#E2E8F0"),
        ("QMainWindow", True, "#0F172A", "#E2E8F0"),
    ]  # ni QWidget normales ni ventanas ocultas
    seen.clear()
    title_filter.eventFilter(window, QEvent(QEvent.Type.WinIdChange))  # el estado nuevo se conserva
    assert seen == [("QMainWindow", True, "#0F172A", "#E2E8F0")]


def test_install_title_bar_theme_applies_to_new_dialogs(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[bool] = []
    monkeypatch.setattr(
        windows_titlebar, "apply_title_bar", lambda widget, *, dark, caption_hex=None, text_hex=None: seen.append(dark) or True
    )
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    title_filter = install_title_bar_theme(app, dark=True, caption_hex="#0F172A", text_hex="#E2E8F0")
    try:
        _shown(qtbot, QDialog())
    finally:
        app.removeEventFilter(title_filter)
    assert seen and set(seen) == {True}


def test_legacy_filter_stays_light(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _windows(monkeypatch)
    legacy = LightTitleBarFilter()
    assert isinstance(legacy, TitleBarThemeFilter)
    dialog = QDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    legacy.eventFilter(dialog, QEvent(QEvent.Type.WindowActivate))
    assert calls == [(20, 0), (35, 0x00FFFFFF), (36, 0x001A1A1A)]


def test_legacy_wrappers_still_exist() -> None:
    for name in (
        "apply_light_title_bar",
        "force_light_color_scheme",
        "LightTitleBarFilter",
        "install_light_title_bar",
    ):
        assert hasattr(windows_titlebar, name)