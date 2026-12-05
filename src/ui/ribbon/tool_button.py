"""Botón grande de herramienta del Ribbon, con tooltip, atajo y bloqueo con motivo."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtWidgets import QToolButton, QToolTip, QWidget

from domain.theme import ThemeTokens
from ui import strings_es
from ui.ribbon.icons import make_icon
from ui.styles.loader import is_theme_change
from ui.strings_es import ToolText


DEFAULT_MIN_WIDTH = 72
COMPACT_MIN_WIDTH = 36
_LABEL_PADDING = 14  # relleno horizontal del QSS (4 + 4), borde (1 + 1) y 4 px de margen
CONTROL_HEIGHT = 30  # altura común de los controles compactos del Ribbon
SYMBOL_POINT_SIZE = 16


class RibbonToolButton(QToolButton):
    """Icono arriba y etiqueta debajo. El tooltip incluye el atajo cuando existe (req. 15.12).

    El atajo solo se muestra: se registra en la ventana principal, porque un botón de una
    pestaña oculta no recibe atajos.
    """

    def __init__(
        self,
        tool: ToolText,
        icon: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tool = tool
        self._blocked_reason: str | None = None
        self._label_lines = 1  # líneas de etiqueta reservadas (ver ``reserve_label_lines``)
        self._icon_name = icon
        self.setObjectName("ribbonButton")
        self.setText(tool.label)
        # Sin mínimo explícito: el layout usa ``minimumSizeHint`` (etiqueta entera).
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if icon is not None:
            self.refresh_icon()
            self.setIconSize(QSize(32, 32))
        self.setToolTip(tool.tooltip_with_shortcut())
        self.setAccessibleName(tool.label.replace("\n", " "))  # el lector de pantalla, en 1 línea

    @property
    def icon_name(self) -> str | None:
        return self._icon_name

    def refresh_icon(self, tokens: ThemeTokens | None = None) -> None:
        """Regenera el icono con los colores de ``tokens`` o del tema activo."""
        if self._icon_name is not None:
            self.setIcon(make_icon(self._icon_name, tokens))

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event):
            self.refresh_icon()  # cambió el tema o el acento

    def _label_width(self) -> int:
        """Ancho que deja ver la etiqueta entera con la fuente vigente (ya aplicada por el QSS)."""
        if self.toolButtonStyle() is not Qt.ToolButtonStyle.ToolButtonTextUnderIcon:
            return 0
        metrics = self.fontMetrics()
        widest = max(metrics.horizontalAdvance(line) for line in self.text().split("\n"))
        return max(DEFAULT_MIN_WIDTH, widest + _LABEL_PADDING)

    def reserve_label_lines(self, lines: int) -> None:
        """Reserva alto para ``lines`` líneas de etiqueta aunque la propia tenga menos.

        Con la etiqueta bajo el icono, Qt dibuja el icono arriba del contenido y centra el texto
        en el espacio restante. Si todos los botones de un grupo tienen la misma altura, sus
        iconos quedan a la misma altura aunque alguna etiqueta ocupe 2 líneas.
        """
        self._label_lines = max(1, lines)
        self.updateGeometry()

    def _extra_label_height(self) -> int:
        if self.toolButtonStyle() is not Qt.ToolButtonStyle.ToolButtonTextUnderIcon:
            return 0
        missing = self._label_lines - (self.text().count("\n") + 1)
        return max(0, missing) * self.fontMetrics().lineSpacing()

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(
            max(hint.width(), self._label_width()), hint.height() + self._extra_label_height()
        )

    def minimumSizeHint(self) -> QSize:
        # Sin esto Qt recortaría la etiqueta con "…" al estrechar la ventana. El alto reservado
        # no se suma aquí: QToolButton.minimumSizeHint ya llama a ``sizeHint`` (virtual).
        hint = super().minimumSizeHint()
        return QSize(max(hint.width(), self._label_width()), hint.height())

    def set_compact(self) -> None:
        """Solo icono (la etiqueta y el atajo quedan en el tooltip) para ahorrar ancho."""
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setMinimumWidth(COMPACT_MIN_WIDTH)

    def set_symbol(self, symbol: str) -> None:
        """Botón compacto con un símbolo de alto contraste (‹ › − +) en lugar de un icono."""
        self.setObjectName("ribbonSymbolButton")
        self.setText(symbol)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.setMinimumWidth(COMPACT_MIN_WIDTH)
        self.setFixedHeight(CONTROL_HEIGHT)
        font = self.font()
        font.setPointSize(SYMBOL_POINT_SIZE)
        font.setBold(True)
        self.setFont(font)

    @property
    def blocked_reason(self) -> str | None:
        return self._blocked_reason

    def set_blocked(self, reason: str | None) -> None:
        """Deshabilita el botón mostrando ``reason`` como tooltip; ``None`` lo habilita."""
        self._blocked_reason = reason
        if reason is None:
            self.setEnabled(True)
            self.setToolTip(self.tool.tooltip_with_shortcut())
        else:
            self.setEnabled(False)
            self.setToolTip(reason)

    def set_document_open(self, document_open: bool) -> None:
        """Atajo para herramientas que requieren un PDF abierto (req. 14.9)."""
        self.set_blocked(None if document_open else strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP)

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        # Con el teclado también se muestra el tooltip (req. 14.3).
        if event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        ):
            QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), self.toolTip(), self)
