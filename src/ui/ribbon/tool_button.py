"""Botón grande de herramienta del Ribbon, con tooltip, atajo y bloqueo con motivo."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFocusEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QStyle, QToolButton, QToolTip, QWidget

from ui import strings_es
from ui.strings_es import ToolText


class RibbonToolButton(QToolButton):
    """Icono arriba y etiqueta debajo. El tooltip incluye el atajo cuando existe (req. 15.12)."""

    def __init__(
        self,
        tool: ToolText,
        icon: QStyle.StandardPixmap | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tool = tool
        self._blocked_reason: str | None = None
        self.setObjectName("ribbonButton")
        self.setText(tool.label)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if icon is not None:
            style = QApplication.style()
            if style is not None:
                self.setIcon(style.standardIcon(icon))
        if tool.shortcut is not None:
            self.setShortcut(QKeySequence(tool.shortcut))
        self.setToolTip(tool.tooltip_with_shortcut())
        self.setAccessibleName(tool.label)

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
