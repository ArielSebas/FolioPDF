"""Callback de progreso que reciben los casos de uso y los adaptadores."""
from __future__ import annotations

from typing import Protocol

from domain.progress import ProgressUpdate


class ProgressCallback(Protocol):
    def __call__(self, update: ProgressUpdate) -> None: ...