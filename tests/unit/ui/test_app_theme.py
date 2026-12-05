"""Cableado del tema en ``ui.app``: tokens según la preferencia y la apariencia del sistema."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from domain.config import AppConfig, AppearanceConfig
from domain.theme import SystemAppearance
from ui import app as ui_app
from ui.styles import loader
from ui.styles.loader import apply_light_theme
from ui.windows_titlebar import TitleBarThemeFilter


class FakeSystemTheme:
    def __init__(self, appearance: SystemAppearance) -> None:
        self.appearance = appearance
        self.reads = 0

    def read_system_appearance(self) -> SystemAppearance:
        self.reads += 1
        return self.appearance


def container(appearance: AppearanceConfig, system: SystemAppearance) -> Any:
    return SimpleNamespace(
        config=AppConfig(appearance=appearance), system_theme=FakeSystemTheme(system)
    )


def test_tokens_follow_system_dark_mode_and_accent() -> None:
    c = container(AppearanceConfig(accent_mode="system"), SystemAppearance(True, "#0F766E"))
    tokens = ui_app.resolve_container_theme(c)
    assert tokens.resolved_theme == "dark"
    assert tokens.accent_hex != "#1D4ED8"
    assert c.system_theme.reads == 1


def test_explicit_light_ignores_system_dark() -> None:
    tokens = ui_app.resolve_container_theme(
        container(AppearanceConfig(theme_mode="light"), SystemAppearance(prefers_dark=True))
    )
    assert tokens.resolved_theme == "light" and tokens.accent_hex == "#1D4ED8"


def test_default_configuration_on_light_windows_is_the_v020_look() -> None:
    tokens = ui_app.resolve_container_theme(container(AppearanceConfig(), SystemAppearance()))
    assert tokens.resolved_theme == "light" and not tokens.accent_adjusted and tokens.window_bg == "#F8FAFC"


def test_apply_theme_and_title_bar_configures_app_and_filter(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    schemes: list[Qt.ColorScheme] = []
    monkeypatch.setattr(
        loader,
        "_set_color_scheme",
        lambda app, *, dark: schemes.append(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light),
    )
    tokens = ui_app.resolve_container_theme(
        container(AppearanceConfig(theme_mode="dark"), SystemAppearance())
    )
    title_filter = ui_app.apply_theme_and_title_bar(qapp, tokens)
    try:
        assert isinstance(title_filter, TitleBarThemeFilter)
        assert schemes == [Qt.ColorScheme.Dark]
        assert qapp.palette().color(QPalette.ColorRole.Window) == QColor(tokens.window_bg)
        assert tokens.accent.lower() in qapp.styleSheet()
        assert title_filter._dark is True
        assert (title_filter._caption_hex, title_filter._text_hex) == (tokens.titlebar_bg, tokens.titlebar_text)
    finally:
        qapp.removeEventFilter(title_filter)
        qapp.setStyleSheet("")
        apply_light_theme(qapp)


def test_ui_container_declares_the_theme_ports() -> None:
    assert {"system_theme", "appearance_store"} <= set(dir(ui_app.UiContainer))


def test_build_container_wires_real_theme_adapters(tmp_path: Any) -> None:
    from folio_app.bootstrap import build_container
    from infrastructure.config.config_writer import JsonAppearanceStore
    from infrastructure.logging_setup import shutdown_logging
    from infrastructure.system.windows_theme import WindowsSystemThemeAdapter

    app_dir, data_dir = tmp_path / "app", tmp_path / "data"
    app_dir.mkdir()
    config_path = tmp_path / "cfg" / "config.json"
    c = build_container(config_path, app_dir=app_dir, data_dir=data_dir)
    try:
        assert isinstance(c.system_theme, WindowsSystemThemeAdapter)
        assert isinstance(c.appearance_store, JsonAppearanceStore)
        assert c.config.appearance == AppearanceConfig()
        assert c.appearance_store.save_appearance(AppearanceConfig(theme_mode="dark")) is True
        assert build_container(config_path, app_dir=app_dir, data_dir=data_dir).config.appearance.theme_mode == "dark"
    finally:
        shutdown_logging()


@pytest.mark.parametrize("name", ["system_theme", "appearance_store"])
def test_app_container_has_theme_fields(name: str) -> None:
    from folio_app.bootstrap import AppContainer

    assert name in AppContainer.__dataclass_fields__