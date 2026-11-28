"""Escritorio, Documentos y Descargas de la persona usuaria (puerto ``UserFoldersPort``).

Usa las carpetas conocidas de Windows (respeta redirecciones como OneDrive) y, si no se pueden
consultar, las carpetas bajo el perfil del usuario.
"""
from __future__ import annotations

import ctypes
import sys
import uuid
from pathlib import Path
from typing import Final

_FOLDER_IDS: Final = (
    "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",  # Escritorio
    "FDD39AD0-238F-46AF-ADB4-6C85480369C7",  # Documentos
    "374DE290-123F-4565-9164-39C4925E467B",  # Descargas
)
_FALLBACK_NAMES: Final = ("Desktop", "Documents", "Downloads")


class _Guid(ctypes.Structure):
    _fields_ = [
        ("data1", ctypes.c_ulong),
        ("data2", ctypes.c_ushort),
        ("data3", ctypes.c_ushort),
        ("data4", ctypes.c_ubyte * 8),
    ]


def _known_folder(folder_id: str) -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        parsed = uuid.UUID(folder_id)
        guid = _Guid(
            parsed.time_low,
            parsed.time_mid,
            parsed.time_hi_version,
            (ctypes.c_ubyte * 8)(*parsed.bytes[8:]),
        )
        buffer = ctypes.c_wchar_p()
        result = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(guid), 0, None, ctypes.byref(buffer)
        )
        try:
            if result != 0 or not buffer.value:
                return None
            return Path(buffer.value)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(buffer)
    except (OSError, AttributeError, ValueError):
        return None


class WindowsUserFolders:
    def search_roots(self) -> tuple[Path, ...]:
        roots: list[Path] = []
        for folder_id, fallback in zip(_FOLDER_IDS, _FALLBACK_NAMES, strict=True):
            roots.append(_known_folder(folder_id) or Path.home() / fallback)
        return tuple(roots)