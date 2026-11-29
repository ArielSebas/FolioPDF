"""Almacén de archivos real: lectura de entradas y escritura atómica con journal.

Flujo de escritura: temporal único en la carpeta del destino (mismo volumen) -> el adaptador
escribe en él -> ``commit`` (``flush`` + ``fsync`` + ``os.replace``). Un original nunca se
sobrescribe a medias: o el reemplazo se completa o el destino previo queda intacto.
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from application.cancellation import CancellationToken
from application.ports.file_store import CleanupReport, InputFileStat, PendingTemp, PendingWrite
from application.ports.system import ClockPort, SleeperPort
from domain.config import AppConfig
from domain.errors import DestinationLockedError, InputUnreadableError, InsufficientSpaceError
from domain.file_policy import InputProblem

TEMP_PREFIX = ".foliopdf-"
OCR_PREFIX = "ocr-"
SCRATCH_PREFIX = "estimate-"
OWN_PREFIXES = (TEMP_PREFIX, OCR_PREFIX, SCRATCH_PREFIX)
_WINERROR_DISK_FULL = 112


class _DiskUsage(NamedTuple):
    total: int
    used: int
    free: int


DiskUsageFn = Callable[[Path], _DiskUsage]


def _real_disk_usage(path: Path) -> _DiskUsage:
    usage = shutil.disk_usage(path)
    return _DiskUsage(usage.total, usage.used, usage.free)


def _is_no_space(error: OSError) -> bool:
    return error.errno == errno.ENOSPC or getattr(error, "winerror", None) == _WINERROR_DISK_FULL


def _is_own_name(name: str) -> bool:
    return name.startswith(OWN_PREFIXES)


class _Journal:
    """Lista de rutas temporales vivas, reescrita atómicamente en cada cambio."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.RLock()

    def load(self) -> set[str]:
        with self._lock:
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return set()
            if not isinstance(data, list):
                return set()
            return {item for item in data if isinstance(item, str)}

    def add(self, entry: Path) -> None:
        with self._lock:
            entries = self.load()
            entries.add(str(entry))
            self._save(entries)

    def remove(self, entry: Path) -> None:
        with self._lock:
            entries = self.load()
            if str(entry) in entries:
                entries.discard(str(entry))
                self._save(entries)

    def _save(self, entries: set[str]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(f"{self._path.name}.{uuid.uuid4().hex[:8]}.new")
            tmp.write_text(json.dumps(sorted(entries)), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            # El journal es una ayuda para la limpieza: un fallo aquí no debe frenar la operación.
            return


class AtomicFileStore:
    """Implementa ``FileStorePort``. ``tmp_dir`` aloja los temporales de OCR."""

    def __init__(
        self,
        config: AppConfig,
        clock: ClockPort,
        sleeper: SleeperPort,
        *,
        journal_path: Path,
        tmp_dir: Path,
        disk_usage: DiskUsageFn = _real_disk_usage,
    ) -> None:
        self._config = config
        self._clock = clock
        self._sleeper = sleeper
        self._journal = _Journal(journal_path)
        self._tmp_dir = tmp_dir
        self._disk_usage = disk_usage
        self._active: set[Path] = set()
        self._active_lock = threading.Lock()

    # --- Lectura -------------------------------------------------------------------------

    def read_header(self, path: Path, n: int) -> bytes:
        try:
            with open(path, "rb") as handle:
                return handle.read(n)
        except OSError as error:
            raise InputUnreadableError(path.name, InputProblem.NO_PERMISSION) from error

    def stat_input(self, path: Path) -> InputFileStat:
        try:
            info = path.stat()
        except OSError:
            return InputFileStat(exists=False, is_regular_file=False, is_readable=False, size_bytes=0)
        is_file = path.is_file()
        readable = False
        if is_file:
            try:
                with open(path, "rb"):
                    readable = True
            except OSError:
                readable = False
        return InputFileStat(
            exists=True, is_regular_file=is_file, is_readable=readable, size_bytes=info.st_size
        )

    def exists(self, path: Path) -> bool:
        return path.exists()

    def list_names(self, folder: Path) -> frozenset[str]:
        try:
            return frozenset(entry.name for entry in folder.iterdir())
        except OSError:
            return frozenset()

    # --- Escritura -----------------------------------------------------------------------

    def begin_write(self, dest: Path, estimated_bytes: int) -> PendingWrite:
        self._check_space(dest.parent, estimated_bytes)
        temp = dest.parent / f"{TEMP_PREFIX}{uuid.uuid4().hex[:12]}.tmp"
        self._register(temp)
        try:
            descriptor = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(descriptor)
        except OSError as error:
            self._unregister(temp)
            if _is_no_space(error):
                raise InsufficientSpaceError(estimated_bytes) from error
            raise
        return _FsPendingWrite(self, dest, temp, is_dir=False, estimated_bytes=estimated_bytes)

    def begin_write_dir(self, final_dir: Path, estimated_bytes: int) -> PendingWrite:
        self._check_space(final_dir.parent, estimated_bytes)
        temp = final_dir.parent / f"{TEMP_PREFIX}{uuid.uuid4().hex[:12]}.tmpdir"
        self._register(temp)
        try:
            temp.mkdir()
        except OSError as error:
            self._unregister(temp)
            if _is_no_space(error):
                raise InsufficientSpaceError(estimated_bytes) from error
            raise
        return _FsPendingWrite(self, final_dir, temp, is_dir=True, estimated_bytes=estimated_bytes)

    def make_ocr_temp(self, suffix: str) -> PendingTemp:
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        path = self._tmp_dir / f"{OCR_PREFIX}{uuid.uuid4().hex}{suffix}"
        self._register(path)
        return _FsPendingTemp(self, path)

    def make_scratch_temp(self, suffix: str) -> PendingTemp:
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        path = self._tmp_dir / f"{SCRATCH_PREFIX}{uuid.uuid4().hex}{suffix}"
        self._register(path)
        return _FsPendingTemp(self, path)

    def _check_space(self, folder: Path, estimated_bytes: int) -> None:
        try:
            free = self._disk_usage(folder).free
        except OSError:
            return  # sin dato fiable: se confía en ENOSPC durante la escritura
        if estimated_bytes > free:
            raise InsufficientSpaceError(estimated_bytes)

    # --- Registro y borrado --------------------------------------------------------------

    def _register(self, temp: Path) -> None:
        with self._active_lock:
            self._active.add(temp)
        self._journal.add(temp)

    def _unregister(self, temp: Path) -> None:
        with self._active_lock:
            self._active.discard(temp)
        self._journal.remove(temp)

    def _delete_once(self, path: Path) -> bool:
        """Un intento de borrado. Un temporal que ya no existe cuenta como borrado."""
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            return not path.exists()
        return True

    def _delete_with_retries(self, path: Path) -> bool:
        """Hasta ``delete_retries`` reintentos, cada uno tras ``delete_retry_wait_s``."""
        if self._delete_once(path):
            return True
        for _ in range(self._config.delete_retries):
            self._sleeper.sleep(self._config.delete_retry_wait_s)
            if self._delete_once(path):
                return True
        return False

    def _discard(self, temp: Path) -> None:
        """Borra el temporal; si persiste el fallo queda en el journal, sin error bloqueante."""
        if self._delete_with_retries(temp):
            self._unregister(temp)
        else:
            with self._active_lock:
                self._active.discard(temp)

    # --- Limpieza de huérfanos -----------------------------------------------------------

    def cleanup_orphans(self, budget_s: float) -> CleanupReport:
        """Elimina solo temporales propios (journal o prefijo propio en el directorio ``tmp``)."""
        started = self._clock.monotonic()
        candidates: dict[Path, None] = {}
        for entry in sorted(self._journal.load()):
            candidates[Path(entry)] = None
        try:
            for child in sorted(self._tmp_dir.iterdir()):
                candidates[child] = None
        except OSError:
            pass
        with self._active_lock:
            active = set(self._active)
        removed = 0
        failed = 0
        exhausted = False
        for path in candidates:
            if path in active or not _is_own_name(path.name):
                continue
            if self._clock.monotonic() - started >= budget_s:
                exhausted = True
                break
            existed = path.exists()
            if self._delete_once(path):
                self._journal.remove(path)
                if existed:
                    removed += 1
            else:
                failed += 1
        return CleanupReport(removed=removed, failed=failed, budget_exhausted=exhausted)


class _FsPendingWrite:
    def __init__(
        self, store: AtomicFileStore, dest: Path, temp: Path, *, is_dir: bool, estimated_bytes: int
    ) -> None:
        self._store = store
        self._dest = dest
        self._temp = temp
        self._is_dir = is_dir
        self._estimated = estimated_bytes
        self._committed = False

    @property
    def temp_path(self) -> Path:
        return self._temp

    def commit(self, token: CancellationToken) -> Path:
        return self.commit_to(self._dest, token)

    def commit_to(self, new_dest: Path, token: CancellationToken) -> Path:
        try:
            self._flush_to_disk()
            token.raise_if_cancelled()  # justo antes del reemplazo
            os.replace(self._temp, new_dest)
        except PermissionError as error:
            raise DestinationLockedError from error  # el temporal se conserva
        except OSError as error:
            if _is_no_space(error):
                raise InsufficientSpaceError(self._estimated) from error
            raise
        self._committed = True
        self._dest = new_dest
        self._store._unregister(self._temp)
        return new_dest

    def _flush_to_disk(self) -> None:
        files = [p for p in self._temp.rglob("*") if p.is_file()] if self._is_dir else [self._temp]
        for file in files:
            with open(file, "rb+") as handle:
                handle.flush()
                os.fsync(handle.fileno())

    def discard(self) -> None:
        if self._committed:
            return
        self._store._discard(self._temp)

    def __enter__(self) -> PendingWrite:
        return self

    def __exit__(self, *exc: object) -> None:
        if not self._committed:
            self.discard()


class _FsPendingTemp:
    def __init__(self, store: AtomicFileStore, path: Path) -> None:
        self._store = store
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def __enter__(self) -> PendingTemp:
        return self

    def __exit__(self, *exc: object) -> None:
        self._store._discard(self._path)
