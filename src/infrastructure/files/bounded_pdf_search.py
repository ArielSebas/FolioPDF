"""Búsqueda de PDFs por nombre con topes estrictos de profundidad, tiempo y carpetas.

Recorre en anchura (lo cercano primero), no entra en enlaces simbólicos ni uniones (``junction``)
y no repite carpetas (comparadas por su ruta real), así que un bucle de enlaces no la atrapa.
Los errores de permisos y de E/S se ignoran en silencio. No registra rutas ni nombres.
"""
from __future__ import annotations

import ntpath
import os
from collections import deque
from collections.abc import Sequence
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_search import FileSearchLimits
from application.ports.system import ClockPort

_PDF_SUFFIX = ".pdf"


def _folder_key(folder: Path) -> str:
    try:
        return ntpath.normcase(os.path.realpath(folder))
    except (OSError, ValueError):
        return ntpath.normcase(str(folder))


class BoundedPdfSearch:
    """Implementa ``PdfFileSearchPort``."""

    def __init__(self, clock: ClockPort) -> None:
        self._clock = clock

    def find_by_name(
        self,
        file_name: str,
        roots: Sequence[Path],
        limits: FileSearchLimits,
        token: CancellationToken,
    ) -> tuple[Path, ...]:
        target = file_name.casefold()
        if not target.endswith(_PDF_SUFFIX):
            return ()
        deadline = self._clock.monotonic() + limits.max_seconds
        visited: set[str] = set()
        found: list[Path] = []
        found_keys: set[str] = set()
        folders = 0
        for root in roots:
            queue: deque[tuple[Path, int]] = deque([(root, 0)])
            while queue:
                if self._must_stop(token, deadline) or folders >= limits.max_folders:
                    return tuple(found)
                folder, depth = queue.popleft()
                key = _folder_key(folder)
                if key in visited:
                    continue
                visited.add(key)
                folders += 1
                try:
                    with os.scandir(folder) as iterator:
                        entries = list(iterator)
                except OSError:
                    continue  # sin permiso o ya no existe
                for entry in entries:
                    if self._must_stop(token, deadline):
                        return tuple(found)
                    try:
                        if entry.is_symlink() or entry.is_junction():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if depth < limits.max_depth:
                                queue.append((Path(entry.path), depth + 1))
                        elif entry.name.casefold() == target and entry.is_file(
                            follow_symlinks=False
                        ):
                            path = Path(entry.path)
                            path_key = ntpath.normcase(str(path))
                            if path_key not in found_keys:
                                found_keys.add(path_key)
                                found.append(path)
                                if len(found) >= limits.max_results:
                                    return tuple(found)
                    except OSError:
                        continue
        return tuple(found)

    def _must_stop(self, token: CancellationToken, deadline: float) -> bool:
        return token.is_cancelled() or self._clock.monotonic() >= deadline