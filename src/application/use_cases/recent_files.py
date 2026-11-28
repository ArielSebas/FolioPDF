"""Historial de «Archivos recientes»: registrar, listar, quitar una entrada y vaciar."""
from __future__ import annotations

import threading
from pathlib import Path

from application.ports.file_store import FileStorePort
from application.ports.recent_files import RecentFilesPort
from domain.recent_files import (
    normalize_recent_path,
    register_recent,
    remove_recent,
    sanitize_recent,
)


class RecentFiles:
    """Ninguna operación lanza errores: el historial es una comodidad, nunca debe frenar la
    apertura de un PDF ni el arranque."""

    def __init__(self, port: RecentFilesPort, files: FileStorePort) -> None:
        self._port = port
        self._files = files
        self._lock = threading.Lock()

    def record_opened(self, path: Path) -> tuple[Path, ...]:
        """Registra ``path`` como el más reciente. Devuelve la lista resultante."""
        with self._lock:
            updated = register_recent(self._port.load(), str(path))
            self._port.save(updated)
            return _as_paths(updated)

    def list_recent(self) -> tuple[Path, ...]:
        with self._lock:
            return _as_paths(sanitize_recent(self._port.load()))

    def remove(self, path: Path) -> tuple[Path, ...]:
        """Quita una entrada concreta (sin distinguir mayúsculas y minúsculas)."""
        with self._lock:
            updated = remove_recent(self._port.load(), str(path))
            self._port.save(updated)
            return _as_paths(updated)

    def replace(self, old: Path, new: Path) -> tuple[Path, ...]:
        """Cambia una ruta vieja por la nueva: la nueva queda primera y la vieja desaparece."""
        with self._lock:
            updated = register_recent(remove_recent(self._port.load(), str(old)), str(new))
            self._port.save(updated)
            return _as_paths(updated)

    def nearest_existing_folder(self, path: Path) -> Path | None:
        """La carpeta contenedora más cercana de ``path`` que existe en disco."""
        folder = path.parent
        while not self._files.exists(folder):
            parent = folder.parent
            if parent == folder:
                return None
            folder = parent
        return folder

    def clear(self) -> None:
        with self._lock:
            self._port.save(())

    def is_available(self, path: Path) -> bool:
        """Verdadero si ``path`` es una entrada válida que sigue existiendo como archivo."""
        if normalize_recent_path(str(path)) is None:
            return False
        try:
            return self._files.stat_input(path).is_regular_file
        except OSError:
            return False


def _as_paths(entries: tuple[str, ...]) -> tuple[Path, ...]:
    return tuple(Path(entry) for entry in entries)
