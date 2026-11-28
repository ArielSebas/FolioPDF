"""Reglas puras del historial de «Archivos recientes». No toca el disco.

- Máximo ``MAX_RECENT_FILES`` entradas, la más reciente primero.
- Una ruta ya registrada no se repite: se mueve al principio. La comparación normaliza la
  ruta y no distingue mayúsculas y minúsculas, como en Windows.
- Solo se aceptan rutas absolutas de Windows de archivos ``.pdf``. Lo que no cumple (por
  ejemplo, contenido ajeno o dañado de un archivo guardado) se descarta sin lanzar errores.
"""
from __future__ import annotations

import ntpath
from collections.abc import Iterable
from typing import Final

from domain.errors import PathInvalidError
from domain.paths import NormalizedPath, same_path, validate_windows_path

MAX_RECENT_FILES: Final = 10
MAX_RECENT_PATH_LENGTH: Final = 259
_PDF_EXTENSION: Final = ".pdf"


def normalize_recent_path(raw: object) -> NormalizedPath | None:
    """Ruta normalizada si ``raw`` sirve como entrada del historial; si no, ``None``."""
    if not isinstance(raw, str):
        return None
    try:
        normalized = validate_windows_path(raw, MAX_RECENT_PATH_LENGTH)
    except PathInvalidError:
        return None
    drive, tail = ntpath.splitdrive(normalized)
    if not drive or not tail.startswith("\\") or tail == "\\":
        return None  # solo rutas absolutas con unidad (o recurso de red), nunca relativas
    if ntpath.splitext(normalized)[1].lower() != _PDF_EXTENSION:
        return None
    return normalized


def _contains(entries: Iterable[NormalizedPath], path: NormalizedPath) -> bool:
    return any(same_path(entry, path) for entry in entries)


def sanitize_recent(raw_entries: Iterable[object]) -> tuple[NormalizedPath, ...]:
    """Depura una lista (de más reciente a más antigua): descarta lo inválido y los repetidos
    y recorta al máximo."""
    kept: list[NormalizedPath] = []
    for raw in raw_entries:
        path = normalize_recent_path(raw)
        if path is None or _contains(kept, path):
            continue
        kept.append(path)
        if len(kept) == MAX_RECENT_FILES:
            break
    return tuple(kept)


def register_recent(entries: Iterable[object], opened: object) -> tuple[NormalizedPath, ...]:
    """Historial tras abrir ``opened``: queda primero; si no es válido, no cambia."""
    current = sanitize_recent(entries)
    path = normalize_recent_path(opened)
    if path is None:
        return current
    return sanitize_recent([path, *current])


def remove_recent(entries: Iterable[object], target: object) -> tuple[NormalizedPath, ...]:
    """Historial sin la entrada ``target`` (comparación sin distinguir mayúsculas)."""
    current = sanitize_recent(entries)
    path = normalize_recent_path(target)
    if path is None:
        return current
    return tuple(entry for entry in current if not same_path(entry, path))
