"""Reloj y espera reales (puertos ``ClockPort`` y ``SleeperPort``)."""
from __future__ import annotations

import time


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()


class SystemSleeper:
    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)
