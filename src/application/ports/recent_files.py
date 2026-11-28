"""Puerto de persistencia del historial de archivos recientes."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class RecentFilesPort(Protocol):
    def load(self) -> tuple[str, ...]:
        """Rutas guardadas, la más reciente primero. Nunca lanza: ante cualquier problema
        (archivo ausente, vacío o dañado) devuelve una tupla vacía."""
        ...

    def save(self, entries: Sequence[str]) -> None:
        """Guarda la lista. Nunca lanza: si no se puede escribir, no hace nada."""
        ...
