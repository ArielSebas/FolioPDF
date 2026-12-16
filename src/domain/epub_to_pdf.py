"""Reglas puras de EPUB a PDF: tamaños, letra, límites defensivos y detección de DRM.
No toca archivos ni motores. El adaptador de ``infrastructure`` abre el ZIP y aplica estas reglas
antes de entregar nada a MuPDF.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from urllib.parse import urlsplit
from xml.parsers import expat

from domain.errors import FileEmptyError, LimitExceededError
from domain.file_policy import LIMIT_KIND_SIZE

MAX_EPUB_BYTES: Final = 50 * 1024 * 1024
"""Peso máximo del ``.epub`` (comprimido)."""
MAX_EPUB_UNCOMPRESSED_BYTES: Final = 150 * 1024 * 1024
"""Suma máxima de lo descomprimido: frena las bombas ZIP."""
MAX_EPUB_ENTRIES: Final = 2000
MAX_ENCRYPTION_XML_BYTES: Final = 1024 * 1024
MAX_METADATA_CHARS: Final = 300
MAX_TOC_TITLE_CHARS: Final = 200

LIMIT_KIND_EPUB_CONTENT: Final = "epub_content"
"""``LimitExceededError.kind`` cuando el EPUB tiene demasiadas entradas o datos descomprimidos."""

FONT_OBFUSCATION_ALGORITHMS: Final = frozenset(
    {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}
)
"""Ofuscación estándar de fuentes incrustadas: no impide leer el texto, no es DRM."""

ALLOWED_LINK_SCHEMES: Final = frozenset({"http", "https", "mailto"})

_DRIVE: Final = re.compile(r"^[A-Za-z]:")
_ENCRYPTED_DATA: Final = "EncryptedData"
_ENCRYPTION_METHOD: Final = "EncryptionMethod"


class EpubPageSize(StrEnum):
    A4 = "A4"
    LETTER = "LETTER"

    @property
    def width_pt(self) -> int:
        return _PAGE_POINTS[self][0]

    @property
    def height_pt(self) -> int:
        return _PAGE_POINTS[self][1]


class EpubFontSize(StrEnum):
    SMALL = "SMALL"
    NORMAL = "NORMAL"
    LARGE = "LARGE"

    @property
    def points(self) -> float:
        return _FONT_POINTS[self]


_PAGE_POINTS: Final[dict[EpubPageSize, tuple[int, int]]] = {
    EpubPageSize.A4: (595, 842),
    EpubPageSize.LETTER: (612, 792),
}
_FONT_POINTS: Final[dict[EpubFontSize, float]] = {
    EpubFontSize.SMALL: 9.5,
    EpubFontSize.NORMAL: 11.0,
    EpubFontSize.LARGE: 13.0,
}


@dataclass(frozen=True)
class EpubToPdfOptions:
    page_size: EpubPageSize = EpubPageSize.A4
    font_size: EpubFontSize = EpubFontSize.NORMAL


def check_epub_size(name: str, size_bytes: int, max_bytes: int = MAX_EPUB_BYTES) -> None:
    """Rechaza un ``.epub`` vacío (``FileEmptyError``) o mayor que ``max_bytes`` (``LimitExceededError``)."""
    if size_bytes < 0:
        raise ValueError(f"size_bytes no puede ser negativo: {size_bytes}")
    if size_bytes == 0:
        raise FileEmptyError(name)
    if size_bytes > max_bytes:
        raise LimitExceededError(name, LIMIT_KIND_SIZE, max_bytes)


def is_safe_epub_entry_name(entry_name: str) -> bool:
    """Nombre de entrada del ZIP sin bytes nulos, sin ruta absoluta, sin unidad y sin ``..``."""
    if not entry_name or "\x00" in entry_name:
        return False
    if entry_name.startswith(("/", "\\")) or _DRIVE.match(entry_name):
        return False
    return all(segment != ".." for segment in re.split(r"[\\/]", entry_name))


def has_epub_drm(encryption_xml: bytes) -> bool:
    """``True`` si ``META-INF/encryption.xml`` cifra contenido con algo distinto de la ofuscación
    de fuentes (IDPF o Adobe).

    Se analiza con expat sin DTD ni entidades: una declaración ``<!DOCTYPE`` o ``<!ENTITY`` se
    trata como XML no fiable. Es conservadora: un XML vacío, dañado, demasiado grande o un
    ``EncryptedData`` sin algoritmo cuentan como DRM, porque no se puede asegurar que el
    contenido sea legible.
    """
    if not encryption_xml.strip() or len(encryption_xml) > MAX_ENCRYPTION_XML_BYTES:
        return True
    scanner = _EncryptionScanner()
    try:
        scanner.feed(encryption_xml)
    except (expat.ExpatError, _UntrustedXml, ValueError):
        return True
    return scanner.found_drm


class _UntrustedXml(Exception):
    """El XML declara un DTD o entidades: no se procesa."""


class _EncryptionScanner:
    """Recorre los ``EncryptedData`` y anota el algoritmo de su ``EncryptionMethod`` directo."""

    def __init__(self) -> None:
        self.found_drm = False
        self._stack: list[str] = []
        self._algorithms: list[str | None] = []

    def feed(self, data: bytes) -> None:
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
        parser.StartDoctypeDeclHandler = self._reject
        parser.EntityDeclHandler = self._reject
        parser.ExternalEntityRefHandler = self._reject_external
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.Parse(data, True)

    @staticmethod
    def _reject(*_args: object) -> None:
        raise _UntrustedXml

    @staticmethod
    def _reject_external(*_args: object) -> int:
        raise _UntrustedXml

    def _start(self, name: str, attributes: dict[str, str]) -> None:
        local = name.rsplit(" ", 1)[-1]
        parent = self._stack[-1] if self._stack else None
        if local == _ENCRYPTED_DATA:
            self._algorithms.append(None)
        elif local == _ENCRYPTION_METHOD and parent == _ENCRYPTED_DATA and self._algorithms:
            self._algorithms[-1] = attributes.get("Algorithm", "").strip()
        self._stack.append(local)

    def _end(self, name: str) -> None:
        local = self._stack.pop() if self._stack else name.rsplit(" ", 1)[-1]
        if local == _ENCRYPTED_DATA and self._algorithms:
            algorithm = self._algorithms.pop()
            if algorithm not in FONT_OBFUSCATION_ALGORITHMS:
                self.found_drm = True


def clean_metadata_text(value: object, max_chars: int = MAX_METADATA_CHARS) -> str:
    """Texto de un metadato o título de índice: sin caracteres de control, con espacios simples
    y como mucho ``max_chars`` caracteres. Lo que no es texto da ``""``."""
    if not isinstance(value, str):
        return ""
    visible = "".join(
        " " if unicodedata.category(char) in ("Cc", "Zl", "Zp") else char for char in value
    )
    return " ".join(visible.split())[:max_chars].strip()


def normalize_toc(
    entries: Sequence[Sequence[object]], page_count: int
) -> list[tuple[int, str, int]]:
    """Índice válido para un PDF de ``page_count`` páginas a partir del del EPUB.

    Se descartan las entradas mal formadas, sin título o con página fuera de ``1..page_count``.
    Los niveles se ajustan para empezar en 1 y no saltar más de un nivel hacia dentro.
    """
    result: list[tuple[int, str, int]] = []
    previous = 0
    for entry in entries:
        if len(entry) < 3:
            continue
        level, title, page = entry[0], entry[1], entry[2]
        if type(level) is not int or type(page) is not int:
            continue
        text = clean_metadata_text(title, MAX_TOC_TITLE_CHARS)
        if not text or not 1 <= page <= page_count:
            continue
        level = max(1, min(level, previous + 1))
        result.append((level, text, page))
        previous = level
    return result


def is_allowed_link_uri(uri: object) -> bool:
    """Solo enlaces web o de correo: nada que abra archivos o programas del equipo."""
    if not isinstance(uri, str) or not uri.strip():
        return False
    if any(unicodedata.category(char) == "Cc" for char in uri):
        return False
    try:
        scheme = urlsplit(uri.strip()).scheme.lower()
    except ValueError:
        return False
    return scheme in ALLOWED_LINK_SCHEMES
