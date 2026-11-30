"""Tamaño fijo y compacto de los diálogos de contraseña (mismo criterio que «Comprimir»)."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QWidget


def fit_dialog(dialog: QDialog, width: int) -> None:
    """Ancho fijo y alto justo para el contenido visible: no se estira ni se recorta.

    Hay que llamarlo otra vez cuando aparece o desaparece un aviso dentro del diálogo.
    """
    layout = dialog.layout()
    if layout is None:
        return
    layout.invalidate()
    layout.activate()
    height = max(layout.totalHeightForWidth(width), layout.totalMinimumSize().height())
    dialog.setFixedSize(width, height)


def repolish(widget: QWidget, state: str) -> None:
    """Asigna ``state`` al widget y reaplica el estilo (los selectores ``[state=...]`` del QSS
    no se reevalúan solos al cambiar la propiedad)."""
    widget.setProperty("state", state)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
