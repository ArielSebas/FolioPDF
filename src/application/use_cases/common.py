"""Piezas compartidas por los casos de uso de escritura."""
from __future__ import annotations

import ntpath
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from application.ports.file_store import FileStorePort
from application.progress import ProgressCallback
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    EmptyRange,
    FolioError,
    InvalidRangeSyntax,
    InvertedRange,
    UnexpectedError,
)
from domain.paths import alternative_name, same_path, validate_windows_path
from domain.progress import ProgressUpdate


class ResultNotice(StrEnum):
    """Avisos informativos que la interfaz muestra junto al resultado."""

    SCANNED_PAGES_MAY_BE_IMAGES = "SCANNED_PAGES_MAY_BE_IMAGES"
    COMPLETED_WITHOUT_OCR = "COMPLETED_WITHOUT_OCR"
    SCANNED_PAGES_WITHOUT_TEXT = "SCANNED_PAGES_WITHOUT_TEXT"
    PROTECTION_NOT_KEPT = "PROTECTION_NOT_KEPT"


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

@contextmanager
def range_errors_with_total(total_pages: int) -> Iterator[None]:
    """Añade el total de páginas a los errores de rango que no lo traen, para el mensaje."""
    try:
        yield
    except (EmptyRange, InvertedRange, InvalidRangeSyntax) as error:
        error.params = {**error.params, "total": total_pages}
        raise


def unique_folder_name(stem: str, label: str, existing: Collection[str]) -> str:
    """``<stem> (<label>)``, o con sufijo ``(n)`` si ya existe una carpeta o archivo así.

    La comparación no distingue mayúsculas y minúsculas.
    """
    base = f"{stem} ({label})"
    if ntpath.normcase(base) not in {ntpath.normcase(name) for name in existing}:
        return base
    return alternative_name(base, existing=set(existing))
