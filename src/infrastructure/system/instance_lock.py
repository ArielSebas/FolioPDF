"""Presencia de instancias con candados de archivo del sistema operativo.

Cada instancia toma, mientras vive, el candado exclusivo de su propio archivo
``instance-<n>.lock`` dentro del directorio de datos. Windows libera el candado cuando el
proceso termina o se cae, así que no quedan registros viejos que engañen. Una instancia es la
única si puede tomar (y soltar enseguida) el candado de todos los demás archivos.

Nunca bloquea: los candados son no bloqueantes y cualquier fallo del sistema de archivos se trata
como "hay otra instancia" (ante la duda no se limpia nada).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Final

if sys.platform == "win32":
    import msvcrt

    def _try_lock(fd: int) -> bool:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass

else:  # pragma: no cover - FolioPDF es solo para Windows; esta rama permite probar en otros
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


MAX_INSTANCES: Final = 16
LOCK_FILE_PATTERN: Final = "instance-{slot}.lock"


class FileInstanceLock:
    """Implementa ``InstanceLockPort``. Un objeto por proceso."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._fd: int | None = None
        self._slot: int | None = None

    def register(self) -> bool:
        if self._fd is not None:
            return True
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        for slot in range(MAX_INSTANCES):
            fd = self._open(slot, create=True)
            if fd is None:
                continue
            if _try_lock(fd):
                self._fd, self._slot = fd, slot
                return True
            os.close(fd)
        return False

    def is_only_instance(self) -> bool:
        if not self.register():
            return False
        for slot in range(MAX_INSTANCES):
            if slot == self._slot:
                continue
            try:
                fd = self._open(slot, create=False)
            except OSError:
                return False  # no se puede comprobar: se asume que hay otra
            if fd is None:
                continue  # ese archivo no existe: nadie lo ha usado
            try:
                if not _try_lock(fd):
                    return False
                _unlock(fd)
            finally:
                os.close(fd)
        return True

    def release(self) -> None:
        fd, self._fd, self._slot = self._fd, None, None
        if fd is None:
            return
        _unlock(fd)
        try:
            os.close(fd)
        except OSError:
            pass

    def _open(self, slot: int, *, create: bool) -> int | None:
        """Descriptor del archivo del ``slot``. ``None`` si no existe y no se pide crearlo, o si
        al crearlo falla. Sin ``create``, cualquier otro error del sistema se propaga."""
        path = self._directory / LOCK_FILE_PATTERN.format(slot=slot)
        flags = os.O_RDWR | (os.O_CREAT if create else 0)
        try:
            return os.open(path, flags)
        except FileNotFoundError:
            return None
        except OSError:
            if create:
                return None
            raise
