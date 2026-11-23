"""Piezas compartidas por los casos de uso de escritura."""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from application.ports.file_store import FileStorePort
from application.progress import ProgressCallback
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    FolioError,
    UnexpectedError,
)
from domain.paths import same_path, validate_windows_path
from domain.progress import ProgressUpdate


class ResultNotice(StrEnum):
    """Avisos informativos que la interfaz muestra junto al resultado."""

    SCANNED_PAGES_MAY_BE_IMAGES = "SCANNED_PAGES_MAY_BE_IMAGES"
    COMPLETED_WITHOUT_OCR = "COMPLETED_WITHOUT_OCR"


@dataclass(frozen=True)
class OperationResult:
    """Archivos escritos (ya confirmados), páginas de cada uno y avisos para la interfaz."""

    outputs: tuple[Path, ...]
    page_counts: tuple[int, ...]
    notices: tuple[ResultNotice, ...] = ()


@contextmanager
def controlled_errors() -> Iterator[None]:
    """Deja pasar los ``FolioError`` y traduce cualquier otra excepción a ``UnexpectedError``."""
    try:
        yield
    except FolioError:
        raise
    except Exception as error:
        raise UnexpectedError() from error


def check_destination(
    files: FileStorePort,
    destination: Path,
    sources: Sequence[Path],
    max_path_length: int,
    *,
    overwrite: bool,
) -> None:
    """Valida la ruta, rechaza destino igual a un origen y destino existente sin permiso.

    ``DestinationExistsError`` no espera ninguna decisión: la interfaz decide y vuelve a llamar
    con ``overwrite=True`` o con otro destino.
    """
    normalized = validate_windows_path(str(destination), max_path_length)
    for source in sources:
        if same_path(normalized, validate_windows_path(str(source), max_path_length)):
            raise DestinationIsSourceError
    if not overwrite and files.exists(destination):
        raise DestinationExistsError(destination.name)


def scaled_progress(
    progress: ProgressCallback, offset: int, total: int
) -> ProgressCallback:
    """Adapta el progreso de un paso a un total mayor que ``total`` unidades."""

    def report(update: ProgressUpdate) -> None:
        done = min(offset + update.done_units, total)
        progress(ProgressUpdate.of(done, total, update.stage))

    return report