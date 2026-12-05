"""Prioridad baja para los hilos de trabajo pesado.

Los bucles de PyMuPDF (render, compresión) retienen el GIL durante cientos de milisegundos. A
prioridad baja el sistema operativo da preferencia al hilo de la interfaz (scroll, arrastre de la
ventana, clics) sobre el trabajo en segundo plano.
"""
from __future__ import annotations

from PySide6.QtCore import QThread, QThreadPool


def use_low_priority(pool: QThreadPool) -> bool:
    """Pone los hilos de ``pool`` a prioridad baja. ``False`` si esta versión de Qt no lo admite."""
    setter = getattr(pool, "setThreadPriority", None)
    if setter is None:
        return False
    try:
        setter(QThread.Priority.LowPriority)
    except Exception:  # noqa: BLE001 - es un ajuste de comodidad: nunca debe impedir el trabajo
        return False
    return True
