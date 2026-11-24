"""Recolección de basura de Python solo en el hilo de la interfaz.

CPython ejecuta la recolección automática de ciclos en el hilo que la dispare, también en un
hilo de ``QThreadPool`` que esté trabajando (por ejemplo, Pillow o pdf2docx creando muchos
objetos). Si en ese momento hay envoltorios de widgets de Qt en ciclos de referencias (por
ejemplo, los de un diálogo ya cerrado), se destruyen fuera del hilo de la interfaz y Qt
queda dañado: el proceso aborta o da un "access violation" poco después en el hilo principal.

``MainThreadGarbageCollector`` desactiva la recolección automática y la ejecuta con un
``QTimer`` en el hilo de la interfaz, respetando los mismos umbrales por generación.
"""
from __future__ import annotations

import gc
from typing import Final

from PySide6.QtCore import QObject, QTimer

DEFAULT_INTERVAL_MS: Final = 500


class MainThreadGarbageCollector(QObject):
    """Debe crearse y arrancarse en el hilo de la interfaz."""

    def __init__(self, interval_ms: int = DEFAULT_INTERVAL_MS, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.check)
        self._was_enabled = gc.isenabled()

    @property
    def active(self) -> bool:
        return self._timer.isActive()

    def start(self) -> None:
        self._was_enabled = gc.isenabled()
        gc.disable()
        self._timer.start()

    def stop(self) -> None:
        """Detiene el temporizador, recolecta una última vez y restaura el estado previo."""
        self._timer.stop()
        gc.collect()
        if self._was_enabled:
            gc.enable()

    def check(self) -> int:
        """Recolecta las generaciones que superan su umbral (como haría CPython)."""
        threshold0, threshold1, threshold2 = gc.get_threshold()
        count0, count1, count2 = gc.get_count()
        if count2 > threshold2:
            return gc.collect(2)
        if count1 > threshold1:
            return gc.collect(1)
        if count0 > threshold0:
            return gc.collect(0)
        return 0
