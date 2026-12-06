"""Contraseñas de PDFs abiertos durante la sesión: solo en memoria, nunca en disco.

``SessionPasswords`` recuerda la contraseña de cada PDF cifrado que la persona abrió, para que
el visor, las miniaturas, la impresión y las demás herramientas lo abran sin volver a pedirla.
Se olvida al cerrar o reemplazar el documento y al cerrar la aplicación. No escribe archivos,
no registra nada y no expone las contraseñas en ``repr``.

Límite honesto: Python no permite borrar con garantías el texto de la memoria; ``forget`` solo
suelta la referencia.
"""
from __future__ import annotations

import ntpath
import threading
from pathlib import Path

import pymupdf

from domain.errors import PasswordProtectedError
from domain.security import Password


def _key(path: Path) -> str:
    return ntpath.normcase(ntpath.abspath(str(path)))


class SessionPasswords:
    """Mapa seguro entre hilos: ruta normalizada -> ``Password``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, Password] = {}

    def remember(self, path: Path, password: Password) -> None:
        with self._lock:
            self._items[_key(path)] = password

    def lookup(self, path: Path) -> Password | None:
        with self._lock:
            return self._items.get(_key(path))

    def forget(self, path: Path | None = None) -> None:
        with self._lock:
            if path is None:
                self._items.clear()
            else:
                self._items.pop(_key(path), None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def __repr__(self) -> str:
        return f"SessionPasswords({len(self)} documentos)"


def try_unlock(
    document: pymupdf.Document, store: SessionPasswords, path: Path, explicit: Password | None
) -> bool:
    """Intenta desbloquear ``document`` con ``explicit`` y, si no, con la contraseña de la
    sesión. Devuelve ``True`` si el documento queda utilizable. No guarda nada."""
    if not document.needs_pass:
        return True
    candidates = [explicit, store.lookup(path)] if explicit is not None else [store.lookup(path)]
    for candidate in candidates:
        if candidate is not None and document.authenticate(candidate.reveal()):
            return True
    return False


def uses_encryption(document: pymupdf.Document) -> bool:
    """El PDF está cifrado de cualquier forma, también si solo restringe permisos.

    Un PDF con contraseña de propietario y sin contraseña de apertura se abre solo: ``needs_pass``
    e ``is_encrypted`` quedan en falso, pero ``metadata["encryption"]`` sigue describiendo el cifrado.
    """
    if document.needs_pass or document.is_encrypted:
        return True
    metadata = document.metadata
    return bool(metadata and metadata.get("encryption"))


def open_unlocked(
    path: Path, store: SessionPasswords, explicit: Password | None = None
) -> tuple[pymupdf.Document, bool]:
    """Abre ``path`` con PyMuPDF y lo desbloquea con la contraseña de la sesión si hace falta.

    Devuelve el documento y si el archivo estaba cifrado (``needs_pass`` no cambia tras
    autenticar y ``is_encrypted`` sí, por eso se mide antes). Lanza
    ``PasswordProtectedError`` si sigue bloqueado. Quien llama cierra el documento.
    """
    document = pymupdf.open(str(path))
    try:
        encrypted = bool(document.needs_pass or document.is_encrypted)
        if not try_unlock(document, store, path, explicit):
            raise PasswordProtectedError(path.name)
    except BaseException:
        document.close()
        raise
    return document, encrypted
