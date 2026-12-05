"""Diálogo «Apariencia» y su botón en el Ribbon: vista previa, cancelar, guardar y avisos."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from pytestqt.qtbot import QtBot

from domain.config import AppConfig, AppearanceConfig
from domain.theme import ACCENT_PRESETS, SystemAppearance, default_light_tokens
from tests.unit.ui.test_search_and_toc import _window
from tests.unit.ui.test_theme_controller import FakeStore, FakeSystemTheme
from ui import app as ui_app
from ui import strings_es
from ui.dialogs.appearance_dialog import AppearanceDialog, swatch_pixmap
from ui.main_window import MainWindow
from ui.ribbon.ribbon_widget import RibbonWidget
from ui.styles.loader import apply_light_theme, current_tokens
from ui.styles.theme_controller import ThemeController

YELLOW = "#FFFF00"  # ilegible como acento en tema claro: se ajusta


@pytest.fixture
def app(qapp: QApplication) -> Iterator[QApplication]:
    yield qapp
    qapp.setStyleSheet("")
    apply_light_theme(qapp)


class Env:
    def __init__(
        self,
        app: QApplication,
        appearance: AppearanceConfig = AppearanceConfig(),
        system: SystemAppearance = SystemAppearance(),
        save_ok: bool = True,
    ) -> None:
        self.system = FakeSystemTheme(system)
        self.store = FakeStore(save_ok)
        self.controller = ThemeController(app, self.system, self.store, appearance)
        self.picks: list[str | None] = []
        self.errors: list[str] = []
        self.previews: list[AppearanceConfig] = []
        original = self.controller.preview

        def spy(candidate: AppearanceConfig) -> Any:
            self.previews.append(candidate)
            return original(candidate)

        self.controller.preview = spy  # type: ignore[method-assign]

    def dialog(self, qtbot: QtBot) -> AppearanceDialog:
        dialog = AppearanceDialog(
            self.controller,
            pick_color=lambda current: self.picks.pop(0) if self.picks else None,
            on_save_error=self.errors.append,
        )
        qtbot.addWidget(dialog)
        dialog.show()
        return dialog


# -- carga inicial -------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["system", "light", "dark"])
def test_initial_theme_reflects_the_controller(qtbot: QtBot, app: QApplication, mode: str) -> None:
    env = Env(app, AppearanceConfig(theme_mode=mode))  # type: ignore[arg-type]
    dialog = env.dialog(qtbot)
    assert [m for m, b in dialog.theme_buttons.items() if b.isChecked()] == [mode]
    assert env.previews == [] and env.store.saved == []  # abrir no cambia ni guarda nada


@pytest.mark.parametrize("mode", ["default", "system", "preset", "custom"])
def test_initial_accent_reflects_the_controller(qtbot: QtBot, app: QApplication, mode: str) -> None:
    env = Env(
        app,
        AppearanceConfig(accent_mode=mode, accent_preset="rose", accent_custom="#7C2D12"),  # type: ignore[arg-type]
    )
    dialog = env.dialog(qtbot)
    assert [m for m, b in dialog.accent_buttons.items() if b.isChecked()] == [mode]
    checked_presets = [k for k, b in dialog.preset_buttons.items() if b.isChecked()]
    assert checked_presets == (["rose"] if mode == "preset" else [])
    assert dialog.custom_hex_label.text() == "#7C2D12"
    assert dialog.candidate() == env.controller.appearance


def test_texts_are_in_spanish_and_show_the_detected_windows_mode(qtbot: QtBot, app: QApplication) -> None:
    dark = Env(app, system=SystemAppearance(prefers_dark=True)).dialog(qtbot)
    assert dark.theme_buttons["system"].text() == "Seguir a Windows (ahora: oscuro)"
    light = Env(app).dialog(qtbot)
    assert light.theme_buttons["system"].text() == "Seguir a Windows (ahora: claro)"
    assert (light.theme_buttons["light"].text(), light.theme_buttons["dark"].text()) == ("Claro", "Oscuro")
    assert light.windowTitle() == "Apariencia" and light.isModal()
    assert [b.text() for b in light.accent_buttons.values()] == [
        "Azul de FolioPDF (predeterminado)",
        "Acento de Windows",
        "Paleta predefinida",
        "Color personalizado",
    ]
    assert (light.reset_button.text(), light.cancel_button.text(), light.save_button.text()) == (
        "Restablecer",
        "Cancelar",
        "Guardar",
    )
    assert light.choose_button.text() == "Elegir color..."
    assert light.save_button.objectName() == "primaryButton" and light.save_button.isDefault()


def test_every_preset_has_a_spanish_name_and_an_accessible_button(qtbot: QtBot, app: QApplication) -> None:
    assert set(strings_es.Appearance.PRESET_NAMES) == set(ACCENT_PRESETS)
    dialog = Env(app).dialog(qtbot)
    assert list(dialog.preset_buttons) == list(ACCENT_PRESETS)
    for key, button in dialog.preset_buttons.items():
        name = strings_es.Appearance.PRESET_NAMES[key]
        assert button.toolTip() == name and button.accessibleName() == name
        assert button.isCheckable() and button.focusPolicy() == Qt.FocusPolicy.StrongFocus
        assert not button.icon().isNull()


def test_system_accent_swatch_or_missing_note(qtbot: QtBot, app: QApplication) -> None:
    known = Env(app, system=SystemAppearance(accent_hex="#0F766E")).dialog(qtbot)
    assert known.system_swatch.isVisibleTo(known) and known.system_note.text() == "#0F766E"
    missing = Env(app).dialog(qtbot)
    assert not missing.system_swatch.isVisibleTo(missing)
    assert missing.system_note.text() == strings_es.Appearance.ACCENT_SYSTEM_MISSING


def test_swatches_are_painted_not_styled(qtbot: QtBot, app: QApplication) -> None:
    pixmap = swatch_pixmap("#336699", 22)
    assert pixmap.toImage().pixelColor(11, 11) == QColor("#336699")
    assert swatch_pixmap("rojo; } x", 22).toImage().pixelColor(11, 11).alpha() == 0  # no válido: vacío
    dialog = Env(app).dialog(qtbot)
    for widget in (dialog.custom_swatch, dialog.system_swatch, *dialog.preset_buttons.values()):
        assert widget.styleSheet() == ""  # ningún color llega a una hoja de estilos


# -- vista previa en vivo --------------------------------------------------------------------------------


def test_theme_change_previews_live_without_saving(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    dialog.theme_buttons["dark"].click()
    assert env.previews == [AppearanceConfig(theme_mode="dark")]
    assert env.controller.tokens.resolved_theme == "dark" == current_tokens().resolved_theme
    assert app.palette().color(QPalette.ColorRole.Window) == QColor(env.controller.tokens.window_bg)
    dialog.theme_buttons["light"].click()
    assert env.controller.tokens == default_light_tokens()
    assert env.store.saved == []


def test_accent_changes_preview_live(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    dialog.preset_buttons["violet"].click()  # elegir un preset activa el modo «paleta»
    assert env.previews[-1] == AppearanceConfig(accent_mode="preset", accent_preset="violet")
    assert dialog.accent_buttons["preset"].isChecked() and dialog.preset_buttons["violet"].isChecked()
    assert env.controller.tokens.accent_hex == ACCENT_PRESETS["violet"]
    dialog.preset_buttons["rose"].click()
    assert not dialog.preset_buttons["violet"].isChecked() and dialog.preset_buttons["rose"].isChecked()
    dialog.accent_buttons["default"].click()
    assert env.controller.tokens.accent_hex == "#1D4ED8"
    assert not any(button.isChecked() for button in dialog.preset_buttons.values())
    assert env.store.saved == []


def test_preset_buttons_work_with_the_keyboard(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    button = dialog.preset_buttons["teal"]
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    assert env.previews[-1].accent_preset == "teal" and env.previews[-1].accent_mode == "preset"


def test_system_accent_mode_uses_the_detected_color(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app, system=SystemAppearance(accent_hex="#7C2D12"))
    dialog = env.dialog(qtbot)
    dialog.accent_buttons["system"].click()
    assert env.controller.tokens.accent_hex == "#7C2D12"


# -- color personalizado ---------------------------------------------------------------------------------------


def test_custom_color_from_the_picker_selects_custom_mode(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    env.picks.append("#7c2d12")
    dialog.choose_button.click()
    assert env.previews[-1] == AppearanceConfig(accent_mode="custom", accent_custom="#7C2D12")
    assert dialog.accent_buttons["custom"].isChecked()
    assert dialog.custom_hex_label.text() == "#7C2D12"
    assert dialog.custom_swatch.pixmap().toImage().pixelColor(11, 11) == QColor("#7C2D12")


def test_cancelled_picker_changes_nothing(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    env.picks.append(None)
    dialog.choose_button.click()
    assert env.previews == [] and dialog.candidate() == AppearanceConfig()
    assert dialog.accent_buttons["default"].isChecked()


@pytest.mark.parametrize("bad", ["rojo", "#12345", "#GGGGGG", "#112233; }", ""])
def test_invalid_picker_values_are_ignored(qtbot: QtBot, app: QApplication, bad: str) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    env.picks.append(bad)
    dialog.choose_button.click()
    assert env.previews == [] and dialog.candidate() == AppearanceConfig()
    assert dialog.custom_hex_label.text() == "#1D4ED8"


def test_default_picker_returns_a_validated_color_or_none(
    qtbot: QtBot, app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui.dialogs import appearance_dialog

    dialog = Env(app).dialog(qtbot)
    seen: list[str] = []

    def fake_get_color(initial: QColor, parent: QWidget, title: str) -> QColor:
        seen.append(initial.name())
        return QColor("#336699")

    monkeypatch.setattr(appearance_dialog.QColorDialog, "getColor", staticmethod(fake_get_color))
    assert dialog._default_pick_color("#1D4ED8") == "#336699" and seen == ["#1d4ed8"]
    monkeypatch.setattr(
        appearance_dialog.QColorDialog, "getColor", staticmethod(lambda *a, **k: QColor())
    )
    assert dialog._default_pick_color("#1D4ED8") is None


# -- aviso de contraste ----------------------------------------------------------------------------------------


def test_contrast_notice_shows_for_adjusted_custom_color_only(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app, AppearanceConfig(theme_mode="light"))
    dialog = env.dialog(qtbot)
    assert not dialog.notice.isVisibleTo(dialog)
    env.picks.append(YELLOW)
    dialog.choose_button.click()
    assert env.controller.tokens.accent_adjusted
    assert dialog.notice.isVisibleTo(dialog)
    assert env.controller.tokens.accent_hex in dialog.notice_label.text()
    assert dialog.notice_label.text() == strings_es.Appearance.CONTRAST_ADJUSTED.format(
        hex=env.controller.tokens.accent_hex
    )
    dialog.accent_buttons["default"].click()  # el azul por defecto no se ajusta en claro
    assert not dialog.notice.isVisibleTo(dialog)


def test_contrast_notice_shows_for_an_adjusted_windows_accent(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app, AppearanceConfig(theme_mode="light"), SystemAppearance(accent_hex=YELLOW))
    dialog = env.dialog(qtbot)
    dialog.accent_buttons["system"].click()
    assert dialog.notice.isVisibleTo(dialog)


def test_contrast_notice_is_hidden_for_default_and_presets_even_if_adjusted(
    qtbot: QtBot, app: QApplication
) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    dialog.theme_buttons["dark"].click()  # el azul por defecto se aclara en oscuro
    assert env.controller.tokens.accent_adjusted
    assert not dialog.notice.isVisibleTo(dialog)  # acento «default»: sin aviso
    dialog.preset_buttons["slate"].click()
    assert env.controller.tokens.accent_adjusted and not dialog.notice.isVisibleTo(dialog)


def test_showing_the_notice_resizes_the_dialog_and_hiding_restores_it(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app, AppearanceConfig(theme_mode="light"))
    dialog = env.dialog(qtbot)
    dialog.theme_buttons["dark"].click()  # la primera vista previa aplica el QSS (cambia las medidas)
    dialog.theme_buttons["light"].click()
    compact = dialog.height()
    env.picks.append(YELLOW)
    dialog.choose_button.click()
    assert dialog.height() > compact
    assert dialog.minimumHeight() == dialog.maximumHeight()  # tamaño fijo (fit_dialog)
    dialog.accent_buttons["default"].click()
    assert dialog.height() == compact


# -- restablecer, cancelar y guardar --------------------------------------------------------------------------


def test_reset_returns_to_the_defaults_and_previews(qtbot: QtBot, app: QApplication) -> None:
    start = AppearanceConfig(theme_mode="dark", accent_mode="custom", accent_custom="#7C2D12")
    env = Env(app, start)
    dialog = env.dialog(qtbot)
    dialog.reset_button.click()
    assert dialog.candidate() == AppearanceConfig()
    assert env.previews[-1] == AppearanceConfig() and env.controller.appearance == AppearanceConfig()
    assert dialog.theme_buttons["system"].isChecked() and dialog.accent_buttons["default"].isChecked()
    assert dialog.custom_hex_label.text() == "#1D4ED8"
    assert env.store.saved == [] and dialog.isVisible()


@pytest.mark.parametrize("how", ["button", "escape", "reject", "close"])
def test_cancelling_always_reverts_to_the_original_without_saving(
    qtbot: QtBot, app: QApplication, how: str
) -> None:
    original = AppearanceConfig(theme_mode="light", accent_mode="preset", accent_preset="teal")
    env = Env(app, original)
    env.controller.preview(original)  # el tema con el que arrancó la aplicación
    baseline = env.controller.tokens
    dialog = env.dialog(qtbot)
    dialog.theme_buttons["dark"].click()
    dialog.preset_buttons["amber"].click()
    assert env.controller.tokens != baseline
    if how == "button":
        dialog.cancel_button.click()
    elif how == "escape":
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
    elif how == "reject":
        dialog.reject()
    else:
        dialog.close()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert env.previews[-1] == original and env.controller.appearance == original
    assert env.controller.tokens == baseline == current_tokens()
    assert env.store.saved == []


def test_save_applies_persists_and_closes(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    dialog.theme_buttons["dark"].click()
    dialog.preset_buttons["emerald"].click()
    chosen = AppearanceConfig(theme_mode="dark", accent_mode="preset", accent_preset="emerald")
    dialog.save_button.click()
    assert env.store.saved == [chosen]
    assert dialog.result() == QDialog.DialogCode.Accepted and not dialog.save_failed
    assert env.controller.appearance == chosen and env.controller.tokens.resolved_theme == "dark"
    assert current_tokens() == env.controller.tokens  # el tema se conserva (no se revierte)
    assert env.errors == []


def test_save_without_changes_still_persists_the_current_choice(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app)
    dialog = env.dialog(qtbot)
    dialog.save_button.click()
    assert env.store.saved == [AppearanceConfig()] and dialog.result() == QDialog.DialogCode.Accepted


def test_failed_save_warns_clearly_and_keeps_the_theme_for_the_session(qtbot: QtBot, app: QApplication) -> None:
    env = Env(app, save_ok=False)
    dialog = env.dialog(qtbot)
    dialog.theme_buttons["dark"].click()
    dialog.save_button.click()
    assert dialog.save_failed and env.errors == [strings_es.Appearance.SAVE_FAILED]
    message = env.errors[0]
    assert "config.json" not in message and "\\" not in message and "Traceback" not in message
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert env.controller.tokens.resolved_theme == "dark" == current_tokens().resolved_theme
    assert env.controller.appearance.theme_mode == "dark"


def test_default_save_error_uses_a_warning_box(
    qtbot: QtBot, app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui.dialogs import appearance_dialog

    shown: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        appearance_dialog, "show_warning", lambda parent, text, title=None: shown.append((text, title))
    )
    env = Env(app, save_ok=False)
    dialog = AppearanceDialog(env.controller)
    qtbot.addWidget(dialog)
    dialog.save_button.click()
    assert shown == [(strings_es.Appearance.SAVE_FAILED, "Apariencia")]


# -- Ribbon, ventana principal y arranque ----------------------------------------------------------------------


def _ribbon(qtbot: QtBot) -> RibbonWidget:
    ribbon = RibbonWidget(QWidget(), QWidget(), QWidget(), QWidget(), QWidget())
    qtbot.addWidget(ribbon)
    ribbon.show()
    return ribbon


def test_ribbon_has_a_compact_appearance_button_in_the_corner(qtbot: QtBot) -> None:
    ribbon = _ribbon(qtbot)
    button = ribbon.appearance_button
    assert button.objectName() == "aboutButton" and not button.icon().isNull()
    assert button.icon().pixmap(18, 18).toImage() == ribbon.appearance_button.icon().pixmap(18, 18).toImage()
    assert button.accessibleName() == "Apariencia"
    assert button.toolTip() == strings_es.Ribbon.APPEARANCE.tooltip
    assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert button.width() == button.height() == 28
    assert button.iconSize().width() == 18 and button.iconSize().height() == 18
    assert button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert button.parent() is ribbon.corner
    left = lambda w: w.mapTo(ribbon, w.rect().topLeft()).x()  # noqa: E731
    assert left(ribbon.shortcuts_button) < left(button) < left(ribbon.about_button)


def test_appearance_button_emits_and_survives_blocked_tools(qtbot: QtBot) -> None:
    ribbon = _ribbon(qtbot)
    with qtbot.waitSignal(ribbon.appearance_requested, timeout=1000):
        ribbon.appearance_button.click()
    ribbon.set_tools_enabled(False)
    assert ribbon.appearance_button.isEnabled() and ribbon.shortcuts_button.isEnabled()
    with qtbot.waitSignal(ribbon.appearance_requested, timeout=1000):
        ribbon.appearance_button.click()


def test_appearance_button_icon_follows_the_theme(qtbot: QtBot, app: QApplication) -> None:
    from ui.styles.loader import apply_theme

    ribbon = _ribbon(qtbot)
    before = ribbon.appearance_button.icon().pixmap(18, 18).toImage()
    env = Env(app, AppearanceConfig(theme_mode="dark"))
    assert apply_theme(app, tokens=env.controller.preview(env.controller.appearance))
    assert ribbon.appearance_button.icon().pixmap(18, 18).toImage() != before


def test_main_window_without_a_controller_ignores_the_button(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(qtbot)
    opened: list[object] = []
    monkeypatch.setattr(AppearanceDialog, "exec", lambda self: opened.append(self) or 0)
    window.show_appearance()  # no falla ni abre nada
    window.ribbon.appearance_button.click()
    assert opened == []


def test_main_window_opens_the_dialog_with_its_controller(
    qtbot: QtBot, app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = Env(app)
    window = MainWindow(theme_controller=env.controller)
    qtbot.addWidget(window)
    seen: list[tuple[str, bool, object]] = []

    def fake_exec(self: AppearanceDialog) -> int:
        seen.append((self.windowTitle(), self.isModal(), self.parent()))
        return 0

    monkeypatch.setattr(AppearanceDialog, "exec", fake_exec)
    window.ribbon.appearance_button.click()
    assert seen == [("Apariencia", True, window)]
    window.set_operation_running(True)  # sigue disponible durante una operación
    window.ribbon.appearance_button.click()
    assert len(seen) == 2


def test_build_main_window_passes_the_theme_controller(
    qtbot: QtBot, app: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from folio_app.bootstrap import build_container
    from infrastructure.logging_setup import shutdown_logging

    captured: dict[str, Any] = {}
    real = ui_app.MainWindow

    def spy(*args: Any, **kwargs: Any) -> MainWindow:
        captured.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(ui_app, "MainWindow", spy)
    env = Env(app)
    (tmp_path / "app").mkdir()
    container = build_container(
        tmp_path / "cfg" / "config.json", app_dir=tmp_path / "app", data_dir=tmp_path / "data"
    )
    try:
        window, _controller = ui_app.build_main_window(container, theme_controller=env.controller)
        qtbot.addWidget(window)
        assert captured["theme_controller"] is env.controller
        window2, _ = ui_app.build_main_window(container)  # sin controlador: sigue funcionando
        qtbot.addWidget(window2)
        assert captured["theme_controller"] is None
        window2.show_appearance()
    finally:
        shutdown_logging()


def test_run_hands_the_theme_controller_to_the_window(
    qtbot: QtBot, app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = Env(app)
    container = SimpleNamespace(config=AppConfig(), system_theme=env.system, appearance_store=env.store)
    received: dict[str, Any] = {}

    class StopRun(Exception):
        pass

    def fake_build(c: Any, dialogs: Any = None, *, theme_controller: Any = None) -> Any:
        received["controller"] = theme_controller
        raise StopRun

    monkeypatch.setattr(ui_app, "build_main_window", fake_build)
    with pytest.raises(StopRun):
        ui_app.run(container, [])  # type: ignore[arg-type]
    controller = received["controller"]
    try:
        assert isinstance(controller, ThemeController) and controller.title_filter is not None
        assert controller.appearance == AppConfig().appearance
    finally:
        assert controller.title_filter is not None
        app.removeEventFilter(controller.title_filter)
