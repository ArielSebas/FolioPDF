"""Puerto de archivos: lectura de entradas y escritura atómica (temporal -> commit/descarte)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken


@dataclass(frozen=True)
class InputFileStat:
    exists: bool
    is_regular_file: bool
    is_readable: bool
    size_bytes: int


@dataclass(frozen=True)
class CleanupReport:
    removed: int
    failed: int
    budget_exhausted: bool


class PendingWrite(Protocol):
    @property
    def temp_path(self) -> Path: ...

    def commit(self, token: CancellationToken) -> Path:
        """fsync + ``os.replace``; devuelve el destino final."""
        ...

    def commit_to(self, new_dest: Path, token: CancellationToken) -> Path: ...

    def discard(self) -> None:
        """Borra el temporal; idempotente."""
        ...

    def __enter__(self) -> PendingWrite: ...

    def __exit__(self, *exc: object) -> None:
        """Descarta si no hubo commit."""
        ...


class PendingTemp(Protocol):
    @property
    def path(self) -> Path: ...

    def __enter__(self) -> PendingTemp: ...

    def __exit__(self, *exc: object) -> None:
        """Borra el temporal."""
        ...


class FileStorePort(Protocol):
    def read_header(self, path: Path, n: int) -> bytes: ...

    def stat_input(self, path: Path) -> InputFileStat: ...

    def exists(self, path: Path) -> bool: ...

    def list_names(self, folder: Path) -> frozenset[str]: ...

    def begin_write(self, dest: Path, estimated_bytes: int) -> PendingWrite: ...

    def begin_write_dir(self, final_dir: Path, estimated_bytes: int) -> PendingWrite: ...

    def make_ocr_temp(self, suffix: str) -> PendingTemp: ...

    def make_scratch_temp(self, suffix: str) -> PendingTemp:
        """Temporal efímero propio (p. ej. para estimar un resultado): se borra al salir del
        ``with`` y, si la aplicación muriera antes, lo limpia el arranque siguiente."""
        ...

    def cleanup_orphans(self, budget_s: float) -> CleanupReport: ...