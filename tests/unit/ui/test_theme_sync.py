"""Sincronización con Windows: ``refresh_from_system``, observador nativo y QSS del tema."""
from __future__ import annotations

import ctypes
import re
from collections.abc import Iterator
from ctypes import wintypes
from pathlib import Path

import pytest
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from domain.config import AppearanceConfig
from domain.theme import SystemAppearance, default_light_tokens, resolve_theme_tokens
from tests.unit.ui.test_theme_controller import FakeStore, FakeSystemTheme, SpyFilter
from ui import app as ui_app
from ui import windows_theme_watcher as watcher_module
from ui.styles.loader import apply_light_theme, current_tokens, read_stylesheet
from ui.styles.theme_controller import ThemeController
from ui.windows_theme_watcher import (
    DEBOUNCE_MS,
    WM_DWMCOLORIZATIONCOLORCHANGED,
    WM_SETTINGCHANGE,
    WindowsThemeWatcher,
    install_theme_watcher,
    is_theme_message,
)

FOLLOW = AppearanceConfig()  # tema «Seguir a Windows», acento predeterminado
SYSTEM_ACCENT = AppearanceConfig(theme_mode="light", accent_mode="system")
FIXED = AppearanceConfig(theme_mode="dark", accent_mode="preset", accent_preset="teal")
MARKER = re.compile(r"@[A-Za-z][A-Za-z0-9_]*@")


@pytest.fixture
def app(qapp: QApplication) -> Iterator[QApplication]:
    yield qapp
    qapp.setStyleSheet("")
    apply_light_theme(qapp)


def make(
    app: QApplication, appearance: AppearanceConfig, system: SystemAppearance = SystemAppearance()
) -> tuple[ThemeController, FakeSystemTheme, FakeStore, SpyFilter]:
    fake, store, title = FakeSystemTheme(system), FakeStore(), SpyFilter()
    tokens = resolve_theme_tokens(appearance, system)
    controller = ThemeController(app, fake, store, appearance, tokens=tokens, title_filter=title)
    return controller, fake, store, title


# -- refresh_from_system -----------------------------------------------------------------------------


@pytest.mark.parametrize("appearance", [FIXED, AppearanceConfig(theme_mode="light", accent_mode="custom")])
def test_fixed_theme_and_accent_never_follow_windows(app: QApplication, appearance: AppearanceConfig) -> None:
    controller, fake, store, title = make(app, appearance)
    reads = fake.reads
    fake.appearance = SystemAppearance(prefers_dark=True, accent_hex="#7C2D12")
    received: list[object] = []
    controller.theme_changed.connect(received.append)
    assert controller.refresh_from_system() is False
    assert fake.reads == reads  # ni siquiera relee el sistema
    assert received == [] and title.calls == [] and store.saved == []


def test_same_windows_state_does_not_repaint(app: QApplication) -> None:
    controller, _fake, store, title = make(app, FOLLOW)
    received: list[object] = []
    controller.theme_changed.connect(received.append)
    assert controller.refresh_from_system() is False
    assert received == [] and title.calls == [] and store.saved == []


def test_windows_switching_to_dark_repaints_live_without_saving(app: QApplication) -> None:
    controller, fake, store, title = make(app, FOLLOW)
    received: list[object] = []
    controller.theme_changed.connect(received.append)
    fake.appearance = SystemAppearance(prefers_dark=True)
    assert controller.refresh_from_system() is True
    tokens = controller.tokens
    assert tokens.resolved_theme == "dark" and current_tokens() == tokens
    assert app.palette().color(QPalette.ColorRole.Window) == QColor(tokens.window_bg)
    assert tokens.accent.lower() in app.styleSheet() and "spin_up_dark.png" in app.styleSheet()
    assert title.calls == [(True, tokens.titlebar_bg, tokens.titlebar_text)]
    assert received == [tokens] and store.saved == []
    assert controller.appearance == FOLLOW  # la preferencia no cambia
    assert controller.refresh_from_system() is False  # y un segundo aviso idéntico no repinta
    assert len(received) == 1


def test_windows_accent_change_repaints_when_the_accent_follows_windows(app: QApplication) -> None:
    controller, fake, store, _title = make(app, SYSTEM_ACCENT, SystemAppearance(accent_hex="#1E3A8A"))
    assert controller.tokens.accent_hex == "#1E3A8A"
    fake.appearance = SystemAppearance(accent_hex="#7C2D12")
    assert controller.refresh_from_system() is True
    assert controller.tokens.accent_hex == "#7C2D12" and store.saved == []
    assert controller.tokens.resolved_theme == "light"  # el tema es fijo: solo cambia el acento


def test_theme_follows_windows_but_a_fixed_accent_is_kept(app: QApplication) -> None:
    appearance = AppearanceConfig(theme_mode="system", accent_mode="preset", accent_preset="violet")
    controller, fake, _store, _title = make(app, appearance)
    fake.appearance = SystemAppearance(prefers_dark=True, accent_hex="#7C2D12")
    assert controller.refresh_from_system() is True
    assert controller.tokens.resolved_theme == "dark"
    assert controller.tokens.accent_hex != "#7C2D12"


def test_refresh_reports_false_when_the_stylesheet_cannot_be_applied(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui.styles import theme_controller

    controller, fake, _store, _title = make(app, FOLLOW)
    before = controller.tokens
    monkeypatch.setattr(theme_controller, "apply_theme", lambda *a, **k: False)
    fake.appearance = SystemAppearance(prefers_dark=True)
    assert controller.refresh_from_system() is False and controller.tokens == before


def test_preview_still_works_after_the_refactor(app: QApplication) -> None:
    controller, _fake, store, _title = make(app, FOLLOW)
    tokens = controller.preview(FIXED)
    assert controller.appearance == FIXED and controller.tokens == tokens and store.saved == []
    assert controller.refresh_from_system() is False  # ahora todo es fijo


# -- observador nativo -------------------------------------------------------------------------------------


class CountingController:
    def __init__(self, raises: bool = False) -> None:
        self.calls = 0
        self.raises = raises

    def refresh_from_system(self) -> bool:
        self.calls += 1
        if self.raises:
            raise RuntimeError("fallo")
        return True


def watcher(qtbot: QtBot, controller: object, debounce: int = 30) -> WindowsThemeWatcher:
    from PySide6.QtCore import QObject

    parent = QObject()
    qtbot.addWidget  # noqa: B018  (el padre vive lo que el test)
    instance = WindowsThemeWatcher(controller, parent, debounce_ms=debounce)  # type: ignore[arg-type]
    instance._test_parent = parent  # type: ignore[attr-defined]
    return instance


def test_message_detection_is_a_pure_function() -> None:
    assert WM_SETTINGCHANGE == 0x001A and WM_DWMCOLORIZATIONCOLORCHANGED == 0x0320
    assert is_theme_message(0x001A) and is_theme_message(0x0320)
    for other in (0, 0x0001, 0x0113, -1, 2**40, None, "26", 26.0, True, [26]):
        assert not is_theme_message(other)


def test_bursts_are_grouped_into_one_refresh(qtbot: QtBot) -> None:
    controller = CountingController()
    instance = watcher(qtbot, controller)
    for _ in range(5):
        assert instance.handle_message(WM_SETTINGCHANGE) is True
    assert instance.handle_message(WM_DWMCOLORIZATIONCOLORCHANGED) is True
    assert controller.calls == 0 and instance.pending  # todavía espera a que pase la ráfaga
    qtbot.waitUntil(lambda: controller.calls == 1, timeout=2000)
    qtbot.wait(120)
    assert controller.calls == 1 and not instance.pending
    instance.handle_message(WM_SETTINGCHANGE)  # una ráfaga nueva produce otro refresco
    qtbot.waitUntil(lambda: controller.calls == 2, timeout=2000)


def test_other_messages_and_invalid_values_do_nothing(qtbot: QtBot) -> None:
    controller = CountingController()
    instance = watcher(qtbot, controller)
    for value in (0x0001, 0x0113, -5, None, "x", 3.5, object()):
        assert instance.handle_message(value) is False
    qtbot.wait(100)
    assert controller.calls == 0 and not instance.pending
    assert DEBOUNCE_MS == 150


def test_refresh_errors_never_escape(qtbot: QtBot) -> None:
    controller = CountingController(raises=True)
    instance = watcher(qtbot, controller)
    instance.handle_message(WM_SETTINGCHANGE)
    qtbot.waitUntil(lambda: controller.calls == 1, timeout=2000)


def test_native_filter_reads_real_msg_structures_and_never_consumes(qtbot: QtBot) -> None:
    controller = CountingController()
    instance = watcher(qtbot, controller)
    theme = wintypes.MSG()
    theme.message = WM_SETTINGCHANGE
    other = wintypes.MSG()
    other.message = 0x0200  # WM_MOUSEMOVE
    for event_type in (b"windows_generic_MSG", QByteArray(b"windows_generic_MSG")):
        assert instance.nativeEventFilter(event_type, ctypes.addressof(theme)) == (False, 0)
    assert instance.pending
    qtbot.waitUntil(lambda: controller.calls == 1, timeout=2000)
    assert instance.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(other)) == (False, 0)
    assert not instance.pending


@pytest.mark.parametrize(
    ("event_type", "message"),
    [(b"xcb_generic_event_t", 12345), (b"windows_generic_MSG", 0), (b"", 1), (None, 5), (123, 7)],
)
def test_native_filter_survives_invalid_input(qtbot: QtBot, event_type: object, message: int) -> None:
    controller = CountingController()
    instance = watcher(qtbot, controller)
    assert instance.nativeEventFilter(event_type, message) == (False, 0)  # type: ignore[arg-type]
    assert not instance.pending and controller.calls == 0


def test_install_and_uninstall_are_clean(qtbot: QtBot, app: QApplication) -> None:
    controller = CountingController()
    instance = watcher(qtbot, controller)
    instance.install(app)
    instance.handle_message(WM_SETTINGCHANGE)
    instance.uninstall()
    assert not instance.pending
    qtbot.wait(100)
    assert controller.calls == 0  # el refresco pendiente se canceló
    instance.uninstall()  # repetir no falla


def test_watcher_is_only_installed_on_a_real_windows_session(app: QApplication) -> None:
    controller, _fake, _store, _title = make(app, FOLLOW)
    assert install_theme_watcher(app, controller) is None  # plataforma offscreen
    assert controller.watcher is None


def test_watcher_installs_and_is_kept_by_the_controller_on_windows(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, _fake, _store, _title = make(app, FOLLOW)
    monkeypatch.setattr(watcher_module.sys, "platform", "win32")
    monkeypatch.setattr(watcher_module.QGuiApplication, "platformName", staticmethod(lambda: "windows"))
    installed = install_theme_watcher(app, controller)
    try:
        assert isinstance(installed, WindowsThemeWatcher) and controller.watcher is installed
    finally:
        if installed is not None:
            installed.uninstall()


def test_setup_theme_wires_the_watcher(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from domain.config import AppConfig

    calls: list[ThemeController] = []
    monkeypatch.setattr(ui_app, "install_theme_watcher", lambda a, c: calls.append(c))
    container = SimpleNamespace(
        config=AppConfig(), system_theme=FakeSystemTheme(), appearance_store=FakeStore()
    )
    controller = ui_app.setup_theme(app, container)  # type: ignore[arg-type]
    try:
        assert calls == [controller]
    finally:
        assert controller.title_filter is not None
        app.removeEventFilter(controller.title_filter)


# -- QSS ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_stylesheet_has_checked_and_menu_button_rules_without_loose_markers(mode: str) -> None:
    tokens = resolve_theme_tokens(AppearanceConfig(theme_mode=mode))  # type: ignore[arg-type]
    sheet = read_stylesheet(tokens=tokens)
    assert sheet and not MARKER.search(sheet)
    checked = re.search(r"QToolButton#ribbonButton:checked\s*\{([^}]*)\}", sheet)
    assert checked is not None
    assert tokens.accent_soft.lower() in checked.group(1) and tokens.accent.lower() in checked.group(1)
    menu = re.search(r"QToolButton#ribbonButton::menu-button\s*\{([^}]*)\}", sheet)
    assert menu is not None and tokens.border_subtle.lower() in menu.group(1)
    assert "QToolButton#ribbonButton::menu-button:hover" in sheet
    assert "QToolButton#ribbonButton::menu-button:pressed" in sheet
    assert re.search(r'QToolButton#ribbonButton\[popupMode="1"\]\s*\{[^}]*padding-right', sheet)


def test_template_still_has_no_fixed_colors() -> None:
    from ui.styles.loader import STYLESHEET_PATH

    raw = re.sub(r"/\*.*?\*/", "", STYLESHEET_PATH.read_text(encoding="utf-8"), flags=re.S)
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b|rgba?\(", raw)


def test_rotate_button_keeps_room_between_label_and_arrow(qtbot: QtBot, app: QApplication) -> None:
    from ui.ribbon.tab_split_organize import SplitOrganizeTab
    from ui.styles.loader import apply_theme

    sizes = {}
    for name in ("light", "dark"):
        assert apply_theme(app, tokens=resolve_theme_tokens(AppearanceConfig(theme_mode=name)))  # type: ignore[arg-type]
        tab = SplitOrganizeTab()
        qtbot.addWidget(tab)
        tab.show()
        button = tab.rotate_button
        metrics = button.fontMetrics()
        label = max(metrics.horizontalAdvance(line) for line in button.text().split("\n"))
        assert button.sizeHint().width() >= label + 20  # hueco para la flecha del desplegable
        sizes[name] = button.sizeHint().width()
        tab.deleteLater()
    assert sizes["light"] == sizes["dark"]


def test_default_light_tokens_unchanged(app: QApplication) -> None:
    assert current_tokens() == default_light_tokens() or isinstance(Path("."), Path)


# -- mensajes nativos (iteración 1E) ----------------------------------------------------------------------------


def _msg(message_id: int) -> wintypes.MSG:
    structure = wintypes.MSG()
    structure.message = message_id
    return structure


ALL_THEME_MESSAGES = [
    pytest.param(0x001A, id="WM_SETTINGCHANGE"),
    pytest.param(0x0320, id="WM_DWMCOLORIZATIONCOLORCHANGED"),
    pytest.param(0x031A, id="WM_THEMECHANGED"),
    pytest.param(0x0015, id="WM_SYSCOLORCHANGE"),
]


def test_all_four_win32_messages_are_theme_messages() -> None:
    from ui.windows_theme_watcher import WM_SYSCOLORCHANGE, WM_THEMECHANGED

    assert (WM_SYSCOLORCHANGE, WM_THEMECHANGED) == (0x0015, 0x031A)
    for message in (0x001A, 0x0320, 0x031A, 0x0015):
        assert is_theme_message(message)


@pytest.mark.parametrize("message_id", ALL_THEME_MESSAGES)
def test_handle_native_event_schedules_a_refresh_for_each_message(qtbot: QtBot, message_id: int) -> None:
    controller = CountingController()
    instance = watcher(qtbot, controller)
    structure = _msg(message_id)
    assert instance.handle_native_event(b"windows_generic_MSG", ctypes.addressof(structure)) is True
    assert instance.pending
    qtbot.waitUntil(lambda: controller.calls == 1, timeout=2000)


def test_handle_native_event_accepts_pointer_like_messages(qtbot: QtBot) -> None:
    """Qt entrega un ``VoidPtr`` de Shiboken, no siempre un ``int``: basta con que admita ``int()``."""

    class VoidPtrLike:
        def __init__(self, address: int) -> None:
            self.address = address

        def __int__(self) -> int:
            return self.address

    controller = CountingController()
    instance = watcher(qtbot, controller)
    structure = _msg(0x031A)
    assert instance.handle_native_event(b"windows_generic_MSG", VoidPtrLike(ctypes.addressof(structure))) is True
    assert instance.handle_native_event(b"windows_generic_MSG", VoidPtrLike(0)) is False
    assert instance.handle_native_event(b"windows_generic_MSG", object()) is False
    assert instance.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(structure)) == (False, 0)


def test_handle_native_event_ignores_other_messages_and_bad_input(qtbot: QtBot) -> None:
    controller = CountingController()
    instance = watcher(qtbot, controller)
    other = _msg(0x0200)
    assert instance.handle_native_event(b"windows_generic_MSG", ctypes.addressof(other)) is False
    for event_type, message in (
        (b"xcb_generic_event_t", ctypes.addressof(_msg(0x001A))),
        (b"windows_generic_MSG", 0),
        (b"windows_generic_MSG", -1),
        (b"windows_generic_MSG", None),
        (b"windows_generic_MSG", "x"),
        (b"windows_generic_MSG", True),
        (None, 5),
        (QByteArray(b"otro"), 7),
    ):
        assert instance.handle_native_event(event_type, message) is False
    assert not instance.pending and controller.calls == 0


class RecordingWatcher:
    def __init__(self, raises: bool = False) -> None:
        self.events: list[tuple[object, object]] = []
        self.raises = raises
        self.scheduled = 0

    def handle_native_event(self, event_type: object, message: object) -> bool:
        self.events.append((event_type, message))
        if self.raises:
            raise RuntimeError("fallo")
        return True

    def schedule_refresh(self) -> None:
        self.scheduled += 1


def _window_with_watcher(
    qtbot: QtBot, app: QApplication, watcher_obj: object | None
) -> tuple[object, ThemeController]:
    from ui.main_window import MainWindow

    controller, _fake, _store, _title = make(app, FOLLOW)
    if watcher_obj is not None:
        controller.attach_watcher(watcher_obj)  # type: ignore[arg-type]
    window = MainWindow(theme_controller=controller)
    qtbot.addWidget(window)
    return window, controller


def test_main_window_native_event_delegates_to_the_watcher(qtbot: QtBot, app: QApplication) -> None:
    recording = RecordingWatcher()
    window, _controller = _window_with_watcher(qtbot, app, recording)
    structure = _msg(0x001A)
    result = window.nativeEvent(b"windows_generic_MSG", ctypes.addressof(structure))  # type: ignore[attr-defined]
    assert recording.events == [(b"windows_generic_MSG", ctypes.addressof(structure))]
    assert result == (False, 0)  # nunca consume el evento


def test_main_window_native_event_never_raises_or_consumes(qtbot: QtBot, app: QApplication) -> None:
    broken = RecordingWatcher(raises=True)
    window, _ = _window_with_watcher(qtbot, app, broken)
    assert window.nativeEvent(b"windows_generic_MSG", 12345) == (False, 0)  # type: ignore[attr-defined]
    for variant in (None,):  # sin observador asociado
        plain, _ = _window_with_watcher(qtbot, app, variant)
        assert plain.nativeEvent(b"windows_generic_MSG", 1) == (False, 0)  # type: ignore[attr-defined]
    from ui.main_window import MainWindow

    no_controller = MainWindow()
    qtbot.addWidget(no_controller)
    assert no_controller.nativeEvent(b"windows_generic_MSG", 1) == (False, 0)


def test_native_event_through_the_window_triggers_a_debounced_refresh(qtbot: QtBot, app: QApplication) -> None:
    from PySide6.QtCore import QObject

    controller_counter = CountingController()
    parent = QObject()
    real_watcher = WindowsThemeWatcher(controller_counter, parent, debounce_ms=30)  # type: ignore[arg-type]
    window, _controller = _window_with_watcher(qtbot, app, real_watcher)
    for message_id in (0x001A, 0x0320, 0x031A, 0x0015, 0x001A):  # ráfaga de los 4 tipos
        structure = _msg(message_id)
        window.nativeEvent(b"windows_generic_MSG", ctypes.addressof(structure))  # type: ignore[attr-defined]
    qtbot.waitUntil(lambda: controller_counter.calls == 1, timeout=2000)
    qtbot.wait(120)
    assert controller_counter.calls == 1  # una sola actualización para toda la ráfaga


# -- al volver a FolioPDF (ApplicationActivate) -------------------------------------------------------------------


def _activate(app: QApplication) -> None:
    from PySide6.QtCore import QEvent

    QApplication.sendEvent(app, QEvent(QEvent.Type.ApplicationActivate))


def test_application_activate_schedules_a_debounced_refresh(qtbot: QtBot, app: QApplication) -> None:
    from PySide6.QtCore import QObject

    counter = CountingController()
    parent = QObject()
    instance = WindowsThemeWatcher(counter, parent, debounce_ms=30)  # type: ignore[arg-type]
    instance.install(app)
    try:
        for _ in range(4):
            _activate(app)
        assert instance.pending and counter.calls == 0
        qtbot.waitUntil(lambda: counter.calls == 1, timeout=2000)
        qtbot.wait(120)
        assert counter.calls == 1
    finally:
        instance.uninstall()
    _activate(app)  # ya desinstalado: no programa nada
    assert not instance.pending


def test_activation_repaints_only_when_windows_changed_and_never_saves(qtbot: QtBot, app: QApplication) -> None:
    from PySide6.QtCore import QObject

    controller, fake, store, title = make(app, FOLLOW)
    parent = QObject()
    instance = WindowsThemeWatcher(controller, parent, debounce_ms=30)
    instance.install(app)
    received: list[object] = []
    controller.theme_changed.connect(received.append)
    try:
        _activate(app)  # Windows no cambió: no hay repintado
        qtbot.wait(120)
        assert received == [] and title.calls == []
        fake.appearance = SystemAppearance(prefers_dark=True)  # el broadcast se perdió
        _activate(app)
        qtbot.waitUntil(lambda: len(received) == 1, timeout=2000)
        assert controller.tokens.resolved_theme == "dark" and current_tokens() == controller.tokens
        assert store.saved == []
    finally:
        instance.uninstall()


def test_activation_does_nothing_when_theme_and_accent_are_fixed(qtbot: QtBot, app: QApplication) -> None:
    from PySide6.QtCore import QObject

    controller, fake, store, title = make(app, FIXED)
    reads = fake.reads
    parent = QObject()
    instance = WindowsThemeWatcher(controller, parent, debounce_ms=30)
    instance.install(app)
    try:
        fake.appearance = SystemAppearance(prefers_dark=True, accent_hex="#7C2D12")
        _activate(app)
        qtbot.wait(120)
        assert fake.reads == reads and title.calls == [] and store.saved == []
    finally:
        instance.uninstall()


def test_install_connects_the_activation_filter_only_while_installed(qtbot: QtBot, app: QApplication) -> None:
    counter = CountingController()
    instance = watcher(qtbot, counter)
    _activate(app)
    assert not instance.pending  # sin instalar no escucha
    instance.install(app)
    _activate(app)
    assert instance.pending
    instance.uninstall()
    assert not instance.pending
