"""Registro local con rotación, sin contenido de usuario.

Solo el espacio de nombres ``foliopdf`` escribe en el archivo; las bibliotecas de terceros
(``pdf2docx``, PyMuPDF...) no llegan a él, porque sus mensajes pueden citar texto del
documento. Los módulos de FolioPDF registran solo código, operación, página y causa técnica.

Como defensa adicional, ``SafeFormatter``:
- recorta cada mensaje a ``MAX_MESSAGE_CHARS`` caracteres;
- en las excepciones escribe la traza (archivo, línea, función) y el tipo, pero nunca el texto
  de la excepción, que en bibliotecas de terceros puede incluir contenido del documento.
Nada se envía por red.
"""
from __future__ import annotations

import logging
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType

LOGGER_NAME = "foliopdf"
LOG_FILE_NAME = "foliopdf.log"
DEFAULT_MAX_BYTES = 1_000_000
DEFAULT_BACKUP_COUNT = 3
MAX_MESSAGE_CHARS = 500
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"

ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None]


class SafeFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if len(message) > MAX_MESSAGE_CHARS:
            message = message[:MAX_MESSAGE_CHARS] + "…"
        safe = logging.makeLogRecord(record.__dict__)
        safe.msg, safe.args = message, None
        safe.exc_info, safe.exc_text, safe.stack_info = None, None, None
        text = super().format(safe)
        if record.exc_info and record.exc_info[0] is not None:
            text += "\n" + _safe_traceback(record.exc_info)
        return text


def _safe_traceback(exc_info: ExcInfo) -> str:
    """Traza de la cadena de excepciones con tipos y ubicaciones, sin mensajes."""
    lines: list[str] = []
    error: BaseException | None = exc_info[1]
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        frames = traceback.extract_tb(error.__traceback__)
        lines.extend(f'  File "{f.filename}", line {f.lineno}, in {f.name}' for f in frames)
        kind = type(error)
        lines.append(f"{kind.__module__}.{kind.__qualname__}")
        error = error.__cause__ or error.__context__
        if error is not None:
            lines.append("causado por:")
    return "\n".join(lines)


def configure_logging(
    log_dir: Path,
    *,
    level: int = logging.INFO,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backup_count: int = DEFAULT_BACKUP_COUNT,
) -> Path:
    """Configura el registro en ``log_dir/foliopdf.log`` y devuelve esa ruta.

    Es idempotente: reemplaza el manejador instalado en una llamada anterior.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / LOG_FILE_NAME
    logger = logging.getLogger(LOGGER_NAME)
    shutdown_logging()
    handler = RotatingFileHandler(
        path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8", delay=True
    )
    handler.setFormatter(SafeFormatter(_FORMAT))
    handler.set_name(_HANDLER_NAME)
    logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
    return path


def shutdown_logging() -> None:
    """Cierra y quita el manejador de archivo de FolioPDF, si existe."""
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        if handler.get_name() == _HANDLER_NAME:
            logger.removeHandler(handler)
            handler.close()


_HANDLER_NAME = "foliopdf-file"
