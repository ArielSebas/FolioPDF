"""Historial de recientes en un JSON pequeño (``recent_files.json``), escrito de forma atómica.

Formato: ``{"version": 1, "files": ["C:\\\\ruta\\\\a.pdf", ...]}``, la más reciente primero. La
escritura usa ``FileStorePort`` (temporal en la misma carpeta + ``fsync`` + ``os.replace``): el
archivo previo queda intacto si algo falla a medias.

Tolerancia a fallos: ausente, vacío, truncado, corrupto, demasiado grande o con otro formato
equivale a «sin historial»; nunca lanza ni bloquea el arranque. Los registros no incluyen
rutas ni nombres de archivo (son datos personales): solo el motivo genérico.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from application.cancellation import ThreadingCancellationToken
from application.ports.file_store import FileStorePort
from domain.recent_files import sanitize_recent

LOGGER = logging.getLogger("foliopdf.recent")

RECENT_FILE_NAME: Final = "recent_files.json"
FORMAT_VERSION: Final = 1
MAX_RECENT_FILE_BYTES: Final = 256 * 1024


class JsonRecentFilesStore:
    """Implementa ``RecentFilesPort``."""

    def __init__(self, path: Path, files: FileStorePort) -> None:
        self._path = path
        self._files = files

    def load(self) -> tuple[str, ...]:
        try:
            if not self._path.is_file():
                return ()
            if self._path.stat().st_size > MAX_RECENT_FILE_BYTES:
                LOGGER.warning("Archivos recientes: archivo demasiado grande; se ignora")
                return ()
            data = json.loads(self._path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):  # ValueError incluye JSON inválido y UnicodeDecodeError
            LOGGER.warning("Archivos recientes: no se pudo leer el historial; se ignora")
            return ()
        raw = data.get("files") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            return ()
        return tuple(sanitize_recent(raw))

    def save(self, entries: Sequence[str]) -> None:
        payload = {"version": FORMAT_VERSION, "files": list(sanitize_recent(entries))}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            with self._files.begin_write(self._path, len(text.encode("utf-8")) * 2) as pending:
                pending.temp_path.write_text(text, encoding="utf-8")
                pending.commit(ThreadingCancellationToken())
        except Exception:  # noqa: BLE001 - el historial nunca debe interrumpir la aplicación
            LOGGER.warning("Archivos recientes: no se pudo guardar el historial")
