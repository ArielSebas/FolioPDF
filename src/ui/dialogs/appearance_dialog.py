"""Diálogo «Apariencia»: tema claro u oscuro y color de acento, con vista previa en vivo.

Cada cambio se aplica al instante con ``ThemeController.preview`` (sin guardar). «Cancelar»,
Esc y cerrar la ventana vuelven siempre a la apariencia con la que se abrió el diálogo;
«Guardar» la aplica y la guarda con ``apply_and_save``. Las muestras de color se dibujan con
``QPainter`` sobre colores validados: nunca se arma una hoja de estilos con ellos.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from domain.config import AppearanceConfig
from domain.theme import (
    ACCENT_PRESETS,
    DEFAULT_ACCENT_HEX,
    AccentMode,
    ThemeMode,
    normalize_hex,
)
from ui import strings_es
from ui.app_icon import load_app_icon
from ui.dialogs.fixed_dialog import fit_dialog, repolish
from ui.dialogs.message_box import show_warning
from ui.styles.loader import current_tokens
from ui.styles.theme_controller import ThemeController

ColorPicker = Callable[[str], str | None]
"""Recibe el color actual (``#RRGGBB``) y devuelve el elegido, o ``None`` si se canceló."""
ErrorNotifier = Callable[[str], None]

_DIALOG_WIDTH = 470
_SWATCH_PX = 22
_PRESET_ICON_PX = 24
_NOTICE_STATE = "warn"
_THEME_MODES: dict[str, ThemeMode] = {"system": "system", "light": "light", "dark": "dark"}
_ACCENT_MODES: dict[str, AccentMode] = {
    "default": "default",
    "system": "system",
    "preset": "preset",
    "custom": "custom",
}


def swatch_pixmap(hex_color: str, size: int, device_ratio: float = 1.0) -> QPixmap:
    """Cuadro redondeado del color. Un valor que no sea ``#RRGGBB`` da una muestra vacía."""
    pixmap = QPixmap(round(size * device_ratio), round(size * device_ratio))
    pixmap.setDevicePixelRatio(device_ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    color = normalize_hex(hex_color)
    if color is None:
        return pixmap
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(color))
    painter.setPen(QColor(current_tokens().border_strong))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 5, 5)
    painter.end()
    return pixmap


class AppearanceDialog(QDialog):
    """Elige tema y acento viendo el resultado de inmediato."""

    def __init__(
        self,
        controller: ThemeController,
        parent: QWidget | None = None,
        *,
        pick_color: ColorPicker | None = None,
        on_save_error: ErrorNotifier | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.Appearance
        self._controller = controller
        self._original = controller.appearance
        self._pick_color = pick_color if pick_color is not None else self._default_pick_color
        self._notify_error = on_save_error if on_save_error is not None else self._default_notify
        self._loading = True
        self.save_failed = False

        start = self._original
        self._theme_mode: ThemeMode = start.theme_mode
        self._accent_mode: AccentMode = start.accent_mode
        self._preset = start.accent_preset
        self._custom = start.accent_custom
        system = controller.read_system_appearance()
        self._system_hex = normalize_hex(system.accent_hex)

        self.setWindowTitle(text.TITLE)
        self.setWindowIcon(load_app_icon())
        self.setModal(True)

        # -- tema ------------------------------------------------------------------------
        now = text.SYSTEM_NOW_DARK if system.prefers_dark else text.SYSTEM_NOW_LIGHT
        self.theme_buttons: dict[str, QRadioButton] = {
            "system": QRadioButton(text.THEME_SYSTEM.format(mode=now)),
            "light": QRadioButton(text.THEME_LIGHT),
            "dark": QRadioButton(text.THEME_DARK),
        }
        self._theme_group = QButtonGroup(self)
        for mode, button in self.theme_buttons.items():
            self._theme_group.addButton(button)
            button.toggled.connect(lambda on, m=mode: self._on_theme_toggled(m, on))

        # -- acento ----------------------------------------------------------------------
        self.accent_buttons: dict[str, QRadioButton] = {
            "default": QRadioButton(text.ACCENT_DEFAULT),
            "system": QRadioButton(text.ACCENT_SYSTEM),
            "preset": QRadioButton(text.ACCENT_PRESET),
            "custom": QRadioButton(text.ACCENT_CUSTOM),
        }
        self._accent_group = QButtonGroup(self)
        for mode, button in self.accent_buttons.items():
            self._accent_group.addButton(button)
            button.toggled.connect(lambda on, m=mode: self._on_accent_toggled(m, on))

        self.system_swatch = QLabel()
        self.system_swatch.setFixedSize(_SWATCH_PX, _SWATCH_PX)
        self.system_note = QLabel()
        self.system_note.setObjectName("hintText")
        self.system_note.setWordWrap(True)

        self.preset_buttons: dict[str, QToolButton] = {}
        for key, hex_color in ACCENT_PRESETS.items():
            name = text.PRESET_NAMES[key]
            swatch_button = QToolButton()
            swatch_button.setObjectName("presetButton")
            swatch_button.setCheckable(True)
            swatch_button.setIcon(QIcon(swatch_pixmap(hex_color, _PRESET_ICON_PX, self.devicePixelRatioF())))
            swatch_button.setIconSize(QSize(_PRESET_ICON_PX, _PRESET_ICON_PX))
            swatch_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            swatch_button.setToolTip(name)
            swatch_button.setAccessibleName(name)
            swatch_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            swatch_button.setCursor(Qt.CursorShape.PointingHandCursor)
            swatch_button.clicked.connect(lambda _checked=False, k=key: self._on_preset_clicked(k))
            self.preset_buttons[key] = swatch_button

        self.custom_swatch = QLabel()
        self.custom_swatch.setFixedSize(_SWATCH_PX, _SWATCH_PX)
        self.custom_hex_label = QLabel()
        self.custom_hex_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.choose_button = QPushButton(text.CHOOSE_COLOR.label)
        self.choose_button.setToolTip(text.CHOOSE_COLOR.tooltip)
        self.choose_button.clicked.connect(self._on_choose_clicked)

        # -- aviso de contraste ---------------------------------------------------------------
        self.notice = QFrame()
        self.notice.setObjectName("appearanceNotice")
        self.notice_label = QLabel()
        self.notice_label.setObjectName("appearanceNoticeText")
        self.notice_label.setWordWrap(True)
        notice_layout = QHBoxLayout(self.notice)
        notice_layout.setContentsMargins(10, 8, 10, 8)
        notice_layout.addWidget(self.notice_label)
        self.notice.setVisible(False)

        # -- botones ------------------------------------------------------------------------
        self.reset_button = QPushButton(text.RESET.label)
        self.reset_button.setToolTip(text.RESET.tooltip)
        self.reset_button.setAutoDefault(False)
        self.cancel_button = QPushButton(text.CANCEL)
        self.cancel_button.setAutoDefault(False)
        self.save_button = QPushButton(text.SAVE.label)
        self.save_button.setToolTip(text.SAVE.tooltip)
        self.save_button.setObjectName("primaryButton")
        self.save_button.setDefault(True)
        self.reset_button.clicked.connect(self._on_reset)
        self.cancel_button.clicked.connect(self.reject)
        self.save_button.clicked.connect(self._on_save)

        self._build_layout()
        self._sync_controls()
        self._loading = False
        self._refresh_notice(current_tokens().accent_adjusted, current_tokens().accent_hex)
        fit_dialog(self, _DIALOG_WIDTH)

    # -- construcción ---------------------------------------------------------------------

    def _build_layout(self) -> None:
        text = strings_es.Appearance
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.addWidget(self._section_title(text.SECTION_THEME))
        for button in self.theme_buttons.values():
            layout.addWidget(button)
        layout.addSpacing(6)
        layout.addWidget(self._section_title(text.SECTION_ACCENT))
        layout.addWidget(self.accent_buttons["default"])

        system_row = QHBoxLayout()
        system_row.addWidget(self.accent_buttons["system"])
        system_row.addWidget(self.system_swatch)
        system_row.addWidget(self.system_note, 1)
        layout.addLayout(system_row)

        layout.addWidget(self.accent_buttons["preset"])
        presets = QHBoxLayout()
        presets.setContentsMargins(22, 0, 0, 0)
        for preset_button in self.preset_buttons.values():
            presets.addWidget(preset_button)
        presets.addStretch(1)
        layout.addLayout(presets)

        custom_row = QHBoxLayout()
        custom_row.addWidget(self.accent_buttons["custom"])
        custom_row.addWidget(self.custom_swatch)
        custom_row.addWidget(self.custom_hex_label)
        custom_row.addStretch(1)
        custom_row.addWidget(self.choose_button)
        layout.addLayout(custom_row)

        layout.addWidget(self.notice)
        layout.addSpacing(6)
        buttons = QHBoxLayout()
        buttons.addWidget(self.reset_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)

    @staticmethod
    def _section_title(title: str) -> QLabel:
        label = QLabel(title)
        label.setObjectName("printSectionTitle")
        return label

    # -- estado ---------------------------------------------------------------------------------

    def candidate(self) -> AppearanceConfig:
        """Apariencia elegida ahora, validada por ``AppearanceConfig``."""
        return AppearanceConfig(
            theme_mode=self._theme_mode,
            accent_mode=self._accent_mode,
            accent_preset=self._preset,
            accent_custom=self._custom,
        )

    def _sync_controls(self) -> None:
        """Refleja el estado interno en los controles, sin disparar vistas previas."""
        text = strings_es.Appearance
        was_loading = self._loading
        self._loading = True
        try:
            self.theme_buttons[self._theme_mode].setChecked(True)
            self.accent_buttons[self._accent_mode].setChecked(True)
            for key, preset_button in self.preset_buttons.items():
                preset_button.setChecked(self._accent_mode == "preset" and key == self._preset)
            ratio = self.devicePixelRatioF()
            self.custom_swatch.setPixmap(swatch_pixmap(self._custom, _SWATCH_PX, ratio))
            self.custom_hex_label.setText(self._custom)
            if self._system_hex is not None:
                self.system_swatch.setPixmap(swatch_pixmap(self._system_hex, _SWATCH_PX, ratio))
                self.system_swatch.setVisible(True)
                self.system_note.setText(self._system_hex)
            else:
                self.system_swatch.setVisible(False)
                self.system_note.setText(text.ACCENT_SYSTEM_MISSING)
        finally:
            self._loading = was_loading

    def _preview(self) -> None:
        """Aplica la selección actual en vivo (no guarda) y actualiza el aviso de contraste."""
        tokens = self._controller.preview(self.candidate())
        self._refresh_notice(tokens.accent_adjusted, tokens.accent_hex)
        self._sync_controls()
        fit_dialog(self, _DIALOG_WIDTH)  # el nuevo QSS cambia las medidas de los controles

    def _refresh_notice(self, adjusted: bool, accent_hex: str) -> None:
        """El aviso solo aplica a un color que eligió la persona (Windows o personalizado)."""
        show = adjusted and self._accent_mode in ("system", "custom")
        if show:
            self.notice_label.setText(strings_es.Appearance.CONTRAST_ADJUSTED.format(hex=accent_hex))
            repolish(self.notice, _NOTICE_STATE)
        if show != self.notice.isVisibleTo(self):
            self.notice.setVisible(show)
            fit_dialog(self, _DIALOG_WIDTH)

    # -- eventos de los controles -----------------------------------------------------------

    def _on_theme_toggled(self, mode: str, checked: bool) -> None:
        if self._loading or not checked:
            return
        self._theme_mode = _THEME_MODES.get(mode, "system")
        self._preview()

    def _on_accent_toggled(self, mode: str, checked: bool) -> None:
        if self._loading or not checked:
            return
        self._accent_mode = _ACCENT_MODES.get(mode, "default")
        self._preview()

    def _on_preset_clicked(self, key: str) -> None:
        if key not in ACCENT_PRESETS:
            return
        self._preset = key
        self._accent_mode = "preset"
        self._preview()

    def _on_choose_clicked(self) -> None:
        chosen = normalize_hex(self._pick_color(self._custom))
        if chosen is None:  # canceló o devolvió algo que no es #RRGGBB
            return
        self._custom = chosen
        self._accent_mode = "custom"
        self._preview()

    def _on_reset(self) -> None:
        default = AppearanceConfig()
        self._theme_mode = default.theme_mode
        self._accent_mode = default.accent_mode
        self._preset = default.accent_preset
        self._custom = default.accent_custom
        self._preview()

    def _on_save(self) -> None:
        _tokens, saved = self._controller.apply_and_save(self.candidate())
        if not saved:
            self.save_failed = True
            self._notify_error(strings_es.Appearance.SAVE_FAILED)
        self.accept()

    def reject(self) -> None:
        """Cancelar, Esc y cerrar la ventana: vuelve a la apariencia original sin guardar."""
        self._controller.preview(self._original)
        super().reject()

    # -- valores por defecto de lo inyectable ------------------------------------------------------

    def _default_pick_color(self, current_hex: str) -> str | None:
        color = QColorDialog.getColor(
            QColor(normalize_hex(current_hex) or DEFAULT_ACCENT_HEX),
            self,
            strings_es.Appearance.COLOR_DIALOG_TITLE,
        )
        return normalize_hex(color.name()) if color.isValid() else None

    def _default_notify(self, message: str) -> None:
        show_warning(self, message, strings_es.Appearance.TITLE)
