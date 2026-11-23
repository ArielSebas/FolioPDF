"""Adaptador de ``ClipboardPort`` sobre el portapapeles de Qt."""
from __future__ import annotations

from PySide6.QtGui import QGuiApplication


class QtClipboard:
    def set_text(self, text: str) -> None:
        """Copia ``text``; lanza ``OSError`` si el portapapeles no está disponible."""
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            raise OSError("portapapeles no disponible")
        clipboard.setText(text)
