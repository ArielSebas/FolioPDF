"""Puertos de la búsqueda acotada de un PDF movido: motor de búsqueda y carpetas del usuario."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken


@dataclass(frozen=True)
class FileSearchLimits:
    """Topes estrictos: la búsqueda termina al alcanzar cualquiera de ellos."""

    max_depth: int = 3  # niveles de subcarpetas bajo cada carpeta raíz
    max_seconds: float = 2.0
    max_folders: int = 2000
    max_results: int = 20


class PdfFileSearchPort(Protocol):
    def find_by_name(
        self,
        file_name: str,
        roots: Sequence[Path],
        limits: FileSearchLimits,
        token: CancellationToken,
    ) -> tuple[Path, ...]:
        """Archivos ``.pdf`` cuyo nombre coincide (sin distinguir mayúsculas) bajo ``roots``.

        Nunca lanza: ignora carpetas ilegibles, no sigue enlaces y devuelve lo hallado si se
        agota un tope o se cancela.
        """
        ...


class UserFoldersPort(Protocol):
    def search_roots(self) -> tuple[Path, ...]:
        """Escritorio, Documentos y Descargas de la persona usuaria."""
        ...