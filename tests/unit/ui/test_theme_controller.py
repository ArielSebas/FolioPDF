"""``ThemeController``: vista previa en vivo sin guardar, guardado y estado global del tema."""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from domain.config import AppearanceConfig
from domain.theme import SystemAppearance, default_light_tokens, resolve_theme_tokens
from ui.styles.loader import apply_light_theme, apply_theme, current_tokens
from ui.styles.theme_controller import ThemeController
from ui.windows_titlebar import TitleBarThemeFilter

DARK = AppearanceConfig(theme_mode="dark", accent_mode="preset", accent_preset="teal")


class FakeSystemTheme:
    def __init__(self, appearance: SystemAppearance = SystemAppearance()) -> None:
        self.appearance = appearance
        self.reads = 0

    def read_system_appearance(self) -> SystemAppearance:
        self.reads += 1
        return self.appearance


class FakeStore:
    def __init__(self, result: bool = True) -> None:
        self.saved: list[AppearanceConfig] = []
        self.result = result

    def save_appearance(self, appearance: AppearanceConfig) -> bool:
        self.saved.append(appearance)
        return self.result


class SpyFilter(TitleBarThemeFilter):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[bool, str, str]] = []

    def set_theme(self, *, dark: bool, caption_hex: str, text_hex: str) -> None:
        self.calls.append((dark, caption_hex, text_hex))
        super().set_theme(dark=dark, caption_hex=caption_hex, text_hex=text_hex)


@pytest.fixture
def app(qapp: QApplication) -> Iterator[QApplication]:
    yield qapp
    qapp.setStyleSheet("")
    apply_light_theme(qapp)


def make(
    app: QApplication,
    system: FakeSystemTheme | None = None,
    store: FakeStore | None = None,
    title_filter: TitleBarThemeFilter | None = None,
) -> tuple[ThemeController, FakeSystemTheme, FakeStore]:
    system = system or FakeSystemTheme()
    store = store or FakeStore()
    controller = ThemeController(app, system, store, AppearanceConfig(), title_filter=title_filter)
    return controller, system, store


def test_initial_state_is_the_default_light_theme(app: QApplication) -> None:
    controller, _, _ = make(app)
    assert controller.tokens == default_light_tokens() == current_tokens()
    assert controller.appearance == AppearanceConfig()
    assert controller.parent() is app


def test_current_tokens_follow_apply_theme_and_only_on_success(app: QApplication, tmp_path: object) -> None:
    dark = resolve_theme_tokens(DARK)
    assert apply_theme(app, tokens=dark) is True
    assert current_tokens() == dark
    from pathlib import Path

    assert apply_theme(app, Path(str(tmp_path)) / "no_existe.qss", tokens=default_light_tokens()) is False
    assert current_tokens() == dark  # un fallo no cambia el estado


def test_preview_applies_everything_without_saving(app: QApplication) -> None:
    title_filter = SpyFilter()
    controller, system, store = make(app, FakeSystemTheme(SystemAppearance(prefers_dark=True)), title_filter=title_filter)
    received: list[object] = []
    controller.theme_changed.connect(received.append)

    tokens = controller.preview(DARK)

    assert store.saved == []  # no toca el disco
    assert tokens.resolved_theme == "dark" and tokens.accent_hex != "#1D4ED8"
    assert controller.tokens == tokens == current_tokens()
    assert controller.appearance == DARK
    assert app.palette().color(QPalette.ColorRole.Window) == QColor(tokens.window_bg)
    assert tokens.accent.lower() in app.styleSheet() and "spin_up_dark.png" in app.styleSheet()
    assert title_filter.calls == [(True, tokens.titlebar_bg, tokens.titlebar_text)]
    assert received == [tokens]
    assert system.reads == 1


def test_preview_reads_the_system_each_time(app: QApplication) -> None:
    system = FakeSystemTheme()
    controller, _, _ = make(app, system)
    system_accent = AppearanceConfig(accent_mode="system")
    first = controller.preview(system_accent)
    system.appearance = SystemAppearance(prefers_dark=False, accent_hex="#7C2D12")
    second = controller.preview(system_accent)
    assert first.accent_hex == "#1D4ED8" and second.accent_hex == "#7C2D12"
    assert controller.read_system_appearance() == system.appearance


def test_preview_can_be_reverted_to_the_original(app: QApplication) -> None:
    controller, _, store = make(app)
    original = controller.appearance
    controller.preview(DARK)
    reverted = controller.preview(original)
    assert reverted == default_light_tokens()
    assert app.palette().color(QPalette.ColorRole.Window) == QColor("#F8FAFC")
    assert store.saved == []


def test_apply_and_save_persists_applies_and_emits(app: QApplication) -> None:
    title_filter = SpyFilter()
    controller, _, store = make(app, title_filter=title_filter)
    received: list[object] = []
    controller.theme_changed.connect(received.append)

    tokens, saved = controller.apply_and_save(DARK)

    assert saved is True and store.saved == [DARK]
    assert tokens.resolved_theme == "dark" and current_tokens() == tokens
    assert received == [tokens]
    assert title_filter.calls and title_filter.calls[-1][0] is True


def test_apply_and_save_reports_a_failed_save_but_keeps_the_applied_theme(app: QApplication) -> None:
    controller, _, store = make(app, store=FakeStore(result=False))
    tokens, saved = controller.apply_and_save(DARK)
    assert saved is False and store.saved == [DARK]
    assert controller.tokens == tokens and tokens.resolved_theme == "dark"


def test_unreadable_stylesheet_leaves_the_state_untouched(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui.styles import theme_controller

    controller, _, store = make(app)
    monkeypatch.setattr(theme_controller, "apply_theme", lambda *a, **k: False)
    received: list[object] = []
    controller.theme_changed.connect(received.append)
    assert controller.preview(DARK) == default_light_tokens()
    assert controller.appearance == AppearanceConfig() and received == [] and store.saved == []


def test_title_filter_can_be_attached_later_without_duplicates(app: QApplication) -> None:
    controller, _, _ = make(app)
    assert controller.title_filter is None
    controller.preview(DARK)  # sin filtro: no falla
    spy = SpyFilter()
    controller.attach_title_filter(spy)
    assert controller.title_filter is spy
    controller.preview(AppearanceConfig(theme_mode="light"))
    assert [call[0] for call in spy.calls] == [False]


def test_setup_theme_keeps_the_filter_in_the_controller(app: QApplication) -> None:
    from types import SimpleNamespace

    from domain.config import AppConfig
    from ui import app as ui_app

    container = SimpleNamespace(
        config=AppConfig(appearance=DARK),
        system_theme=FakeSystemTheme(),
        appearance_store=FakeStore(),
    )
    controller = ui_app.setup_theme(app, container)  # type: ignore[arg-type]
    try:
        assert isinstance(controller.title_filter, TitleBarThemeFilter)
        assert controller.tokens.resolved_theme == "dark" and current_tokens() == controller.tokens
        assert controller.appearance == DARK
    finally:
        assert controller.title_filter is not None
        app.removeEventFilter(controller.title_filter)
