"""Coordina el tema en vivo: aplica QSS, paleta y barra de título, y opcionalmente lo guarda.

La interfaz de Apariencia usa ``preview`` mientras la persona explora opciones (no escribe en
disco) y ``apply_and_save`` al confirmar. Los widgets pintados a mano no se suscriben a
``theme_changed``: leen ``ui.styles.loader.current_tokens()`` y se repintan con el evento
``ApplicationPaletteChange`` que Qt envía al cambiar la paleta.
"""
from __future__ import annotations

from typing import Protocol

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from application.ports.theme import AppearanceStorePort, SystemThemePort
from domain.config import AppearanceConfig
from domain.theme import SystemAppearance, ThemeTokens, default_light_tokens, resolve_theme_tokens
from ui.styles.loader import apply_theme
from ui.windows_titlebar import TitleBarThemeFilter


class ThemeWatcher(Protocol):
    """Lo que el controlador y la ventana necesitan del observador de Windows."""

    def handle_native_event(self, event_type: object, message: object) -> bool: ...

    def schedule_refresh(self) -> None: ...


class ThemeController(QObject):
    """Estado y cambios del tema de la aplicación."""

    theme_changed = Signal(object)  # ThemeTokens ya aplicados

    def __init__(
        self,
        app: QApplication,
        system_theme: SystemThemePort,
        appearance_store: AppearanceStorePort,
        appearance: AppearanceConfig,
        tokens: ThemeTokens | None = None,
        title_filter: TitleBarThemeFilter | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent if parent is not None else app)
        self._app = app
        self._system_theme = system_theme
        self._store = appearance_store
        self._appearance = appearance
        self._tokens = tokens if tokens is not None else default_light_tokens()
        self._title_filter = title_filter
        self._watcher: ThemeWatcher | None = None

    @property
    def appearance(self) -> AppearanceConfig:
        """Apariencia aplicada ahora (guardada o en vista previa)."""
        return self._appearance

    @property
    def tokens(self) -> ThemeTokens:
        return self._tokens

    @property
    def title_filter(self) -> TitleBarThemeFilter | None:
        return self._title_filter

    def attach_title_filter(self, title_filter: TitleBarThemeFilter) -> None:
        """Asocia el filtro ya instalado en la aplicación (no se crean filtros duplicados)."""
        self._title_filter = title_filter

    def attach_watcher(self, watcher: ThemeWatcher) -> None:
        """Conserva el observador de Windows mientras viva el controlador."""
        self._watcher = watcher

    @property
    def watcher(self) -> ThemeWatcher | None:
        return self._watcher

    def read_system_appearance(self) -> SystemAppearance:
        return self._system_theme.read_system_appearance()

    def preview(self, appearance: AppearanceConfig) -> ThemeTokens:
        """Aplica ``appearance`` en vivo sin guardarla. Devuelve los tokens aplicados.

        Si el tema no se pudo aplicar (hoja de estilos ilegible) no cambia nada y devuelve los
        tokens vigentes.
        """
        tokens = resolve_theme_tokens(appearance, self.read_system_appearance())
        if not self._apply(appearance, tokens):
            return self._tokens
        return tokens

    def refresh_from_system(self) -> bool:
        """Vuelve a leer Windows y repinta solo si cambió el resultado (nunca guarda).

        Sin efecto si ni el tema ni el acento siguen a Windows. ``True`` si se aplicó un tema
        nuevo.
        """
        appearance = self._appearance
        if appearance.theme_mode != "system" and appearance.accent_mode != "system":
            return False
        tokens = resolve_theme_tokens(appearance, self.read_system_appearance())
        if tokens == self._tokens:
            return False
        return self._apply(appearance, tokens)

    def _apply(self, appearance: AppearanceConfig, tokens: ThemeTokens) -> bool:
        """QSS, paleta y barra de título; actualiza el estado y avisa. ``False`` si no se pudo."""
        if not apply_theme(self._app, tokens=tokens):
            return False
        self._appearance = appearance
        self._tokens = tokens
        if self._title_filter is not None:
            self._title_filter.set_theme(
                dark=tokens.resolved_theme == "dark",
                caption_hex=tokens.titlebar_bg,
                text_hex=tokens.titlebar_text,
            )
        self.theme_changed.emit(tokens)
        return True

    def apply_and_save(self, appearance: AppearanceConfig) -> tuple[ThemeTokens, bool]:
        """Aplica en vivo y guarda en ``config.json``. ``False`` si no se pudo guardar."""
        tokens = self.preview(appearance)
        return tokens, self._store.save_appearance(appearance)
