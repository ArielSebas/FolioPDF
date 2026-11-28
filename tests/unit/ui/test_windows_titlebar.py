"""El helper de barra de título clara es seguro: nunca lanza y solo actúa en Windows real."""
from __future__ import annotations

import sys

import pytest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from ui import windows_titlebar
from ui.dialogs.about_dialog import AboutDialog


def test_returns_false_without_a_real_windows_display(qtbot: QtBot) -> None:
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()
    assert windows_titlebar.apply_light_title_bar(widget) is False  # plataforma offscreen


def test_never_raises_even_if_the_native_call_fails(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()
    monkeypatch.setattr(windows_titlebar.sys, "platform", "win32")
    monkeypatch.setattr(windows_titlebar.QGuiApplication, "platformName", staticmethod(lambda: "windows"))

    def boom(hwnd: int, attribute: int, value: int) -> bool:
        raise OSError("dwmapi no disponible")

    monkeypatch.setattr(windows_titlebar, "_set_dwm_attribute", boom)
    assert windows_titlebar.apply_light_title_bar(widget) is False


def test_asks_for_light_mode_and_falls_back_to_the_legacy_attribute(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()
    calls: list[tuple[int, int]] = []

    def fake(hwnd: int, attribute: int, value: int) -> bool:
        calls.append((attribute, value))
        return attribute == windows_titlebar.DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY

    monkeypatch.setattr(windows_titlebar.sys, "platform", "win32")
    monkeypatch.setattr(windows_titlebar.QGuiApplication, "platformName", staticmethod(lambda: "windows"))
    monkeypatch.setattr(windows_titlebar, "_set_dwm_attribute", fake)
    assert windows_titlebar.apply_light_title_bar(widget) is True
    assert windows_titlebar.DWMWA_USE_IMMERSIVE_DARK_MODE == 20
    # 0 = modo claro; luego, en Windows 11, color de barra blanco y texto casi negro (COLORREF).
    assert calls == [(20, 0), (19, 0), (35, 0x00FFFFFF), (36, 0x001A1A1A)]
    assert windows_titlebar.DWMWA_CAPTION_COLOR == 35 and windows_titlebar.DWMWA_TEXT_COLOR == 36


def test_dwm_call_returns_false_for_a_bogus_window_or_other_platform() -> None:
    if sys.platform == "win32":
        assert windows_titlebar._set_dwm_attribute(0, 20, 0) is False  # HWND nulo: error de DWM
    else:
        assert windows_titlebar._set_dwm_attribute(1, 20, 0) is False


def test_filter_applies_to_dialogs_and_windows_but_not_other_widgets(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(
        windows_titlebar, "apply_light_title_bar", lambda widget: seen.append(type(widget).__name__) or True
    )
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    title_filter = windows_titlebar.install_light_title_bar(app)
    try:
        dialog = AboutDialog("1.0", lambda url: True)
        qtbot.addWidget(dialog)
        dialog.show()
        plain = QWidget()
        qtbot.addWidget(plain)
        plain.show()
    finally:
        app.removeEventFilter(title_filter)
    assert seen and set(seen) == {"AboutDialog"}  # nunca para un QWidget normal (reaplica varias veces)


def test_caption_colors_are_still_set_when_the_dark_mode_attribute_is_unsupported(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()
    calls: list[int] = []
    monkeypatch.setattr(windows_titlebar.sys, "platform", "win32")
    monkeypatch.setattr(windows_titlebar.QGuiApplication, "platformName", staticmethod(lambda: "windows"))
    monkeypatch.setattr(
        windows_titlebar, "_set_dwm_attribute", lambda hwnd, attribute, value: calls.append(attribute) or False
    )
    assert windows_titlebar.apply_light_title_bar(widget) is False  # sin error
    assert calls[-2:] == [35, 36]


def test_light_color_scheme_is_requested_defensively(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    assert windows_titlebar.force_light_color_scheme(app) is True  # PySide6 6.8+ lo admite

    class _OldHints:
        pass

    class _OldApp:
        def styleHints(self) -> _OldHints:
            return _OldHints()

    assert windows_titlebar.force_light_color_scheme(_OldApp()) is False  # type: ignore[arg-type]

    class _FailingHints:
        def setColorScheme(self, scheme: object) -> None:
            raise RuntimeError("no disponible")

    class _FailingApp:
        def styleHints(self) -> _FailingHints:
            return _FailingHints()

    assert windows_titlebar.force_light_color_scheme(_FailingApp()) is False  # type: ignore[arg-type]


def test_filter_reapplies_on_show_deferred_winid_change_and_activation(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent

    seen: list[str] = []
    monkeypatch.setattr(
        windows_titlebar, "apply_light_title_bar", lambda widget: seen.append(type(widget).__name__) or True
    )
    dialog = AboutDialog("1.0", lambda url: True)
    qtbot.addWidget(dialog)
    title_filter = windows_titlebar.LightTitleBarFilter()
    for event_type in (QEvent.Type.WinIdChange, QEvent.Type.WindowActivate):
        title_filter.eventFilter(dialog, QEvent(event_type))
    assert seen == ["AboutDialog", "AboutDialog"]
    seen.clear()
    title_filter.eventFilter(dialog, QEvent(QEvent.Type.Show))
    assert seen == ["AboutDialog"]  # inmediato
    qtbot.waitUntil(lambda: len(seen) == 2, timeout=2000)  # y otra vez en el siguiente turno
    title_filter.eventFilter(dialog, QEvent(QEvent.Type.Hide))
    QCoreApplication.processEvents()
    assert len(seen) == 2


def test_deferred_reapply_survives_a_destroyed_widget(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_deleted(widget: QWidget) -> bool:
        raise RuntimeError("Internal C++ object already deleted")

    monkeypatch.setattr(windows_titlebar, "apply_light_title_bar", raise_deleted)
    windows_titlebar._apply_if_alive(QWidget())  # no lanza
