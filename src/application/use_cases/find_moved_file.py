"""Busca de forma acotada un PDF reciente que cambió de lugar. Nunca abre nada por su cuenta."""
from __future__ import annotations

import ntpath
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_search import FileSearchLimits, PdfFileSearchPort, UserFoldersPort
from application.ports.file_store import FileStorePort
from domain.recent_files import normalize_recent_path

PDF_MAGIC = b"%PDF-"


class FindMovedFile:
    """Rastrea la carpeta original (si existe), Escritorio, Documentos y Descargas.

    Solo devuelve candidatos: la persona elige y confirma cuál abrir. Nunca lanza.
    """

    def __init__(
        self,
        search: PdfFileSearchPort,
        folders: UserFoldersPort,
        files: FileStorePort,
        limits: FileSearchLimits | None = None,
    ) -> None:
        self._search = search
        self._folders = folders
        self._files = files
        self._limits = limits if limits is not None else FileSearchLimits()

    def execute(self, missing: Path, token: CancellationToken) -> tuple[Path, ...]:
        if not missing.name or normalize_recent_path(str(missing)) is None:
            return ()
        try:
            found = self._search.find_by_name(
                missing.name, self._roots(missing), self._limits, token
            )
        except Exception:  # noqa: BLE001 - la búsqueda es una ayuda: sin resultados, no error
            return ()
        return tuple(path for path in found if self._is_real_pdf(path))

    def _roots(self, missing: Path) -> list[Path]:
        candidates: list[Path] = []
        if self._files.exists(missing.parent):
            candidates.append(missing.parent)
        try:
            candidates.extend(self._folders.search_roots())
        except Exception:  # noqa: BLE001
            pass
        roots: list[Path] = []
        seen: set[str] = set()
        for root in candidates:
            key = ntpath.normcase(str(root))
            if key not in seen:
                seen.add(key)
                roots.append(root)
        return roots

    def _is_real_pdf(self, path: Path) -> bool:
        try:
            return self._files.read_header(path, len(PDF_MAGIC)) == PDF_MAGIC
        except Exception:  # noqa: BLE001
            return False