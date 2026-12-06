"""Cesión cooperativa del GIL por tiempo para los bucles largos de PyMuPDF.

PyMuPDF no suelta el GIL en sus llamadas: un bucle de cientos de páginas congela la interfaz
(scroll del visor, miniaturas). ``GilYield.tick`` duerme una pausa corta cuando el trabajo continuo
supera el presupuesto, de modo que las ráfagas cortas no pierden velocidad.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Final

YIELD_BUDGET_S: Final = 0.012  # trabajo continuo máximo antes de ceder
YIELD_PAUSE_S: Final = 0.004  # duración de cada cesión


class GilYield:
    """Cede el GIL (``sleep``) cuando el trabajo continuo supera ``budget_s``."""

    def __init__(
        self,
        *,
        budget_s: float = YIELD_BUDGET_S,
        pause_s: float = YIELD_PAUSE_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._budget_s = budget_s
        self._pause_s = pause_s
        self._clock = clock
        self._sleep = sleep
        self._last = clock()

    def tick(self) -> None:
        if self._clock() - self._last >= self._budget_s:
            self._sleep(self._pause_s)
            self._last = self._clock()
