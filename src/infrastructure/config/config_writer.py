"""Guardado seguro de ``appearance`` en el ``config.json`` del usuario.

Solo se actualiza la clave ``appearance``: las demás (correo del desarrollador, límites, rutas de
Tesseract...) se conservan tal cual. Un archivo existente pero ilegible, corrupto o que no sea un
objeto JSON nunca se sobrescribe. La escritura es atómica (temporal único + ``os.replace``) y los
mensajes de registro no incluyen valores del usuario ni rutas.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
from pathlib import Path
from typing import Any

from domain.config import AppearanceConfig, is_network_path
from infrastructure.config.config_loader import MAX_CONFIG_BYTES

LOGGER = logging.getLogger("foliopdf.config")

APPEARANCE_KEY = "appearance"


class JsonAppearanceStore:
    """Implementa ``AppearanceStorePort`` sobre ``config_path``. Nunca lanza."""

    def __init__(self, config_path: Path) -> None:
        self._path = config_path

    def save_appearance(self, appearance: AppearanceConfig) -> bool:
        try:
            return self._save(appearance)
        except Exception:  # noqa: BLE001 - guardar la apariencia nunca debe romper la aplicación
            LOGGER.warning("Apariencia: no se pudo guardar la configuración")
            return False

    def _save(self, appearance: AppearanceConfig) -> bool:
        path = self._path
        if is_network_path(str(path)):
            LOGGER.warning("Apariencia: no se guarda en una ruta de red")
            return False
        if _is_link(path) or _is_link(path.parent):
            LOGGER.warning("Apariencia: no se guarda a través de un enlace simbólico")
            return False
        data = self._read_existing(path)
        if data is None:
            return False
        data[APPEARANCE_KEY] = appearance.model_dump()
        text = json.dumps(data, ensure_ascii=False, indent=2)
        payload = text.encode("utf-8")
        if len(payload) > MAX_CONFIG_BYTES:
            LOGGER.warning("Apariencia: el archivo de configuración resultaría demasiado grande")
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_atomically(path, payload)
        return True

    @staticmethod
    def _read_existing(path: Path) -> dict[str, Any] | None:
        """``{}`` si no existe; ``None`` si existe pero no se puede leer como objeto JSON."""
        if not path.exists():
            return {}
        try:
            if path.stat().st_size > MAX_CONFIG_BYTES:
                LOGGER.warning("Apariencia: config.json es demasiado grande; no se modifica")
                return None
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, ValueError):
            LOGGER.warning("Apariencia: config.json no se puede leer; no se modifica")
            return None
        if not isinstance(loaded, dict):
            LOGGER.warning("Apariencia: config.json no es un objeto JSON; no se modifica")
            return None
        return loaded


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _write_atomically(path: Path, payload: bytes) -> None:
    temp = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    fd = os.open(temp, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
