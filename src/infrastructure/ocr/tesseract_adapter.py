"""Adaptador de OCR sobre el binario portable de Tesseract.

Tesseract se invoca siempre como subproceso con una lista de argumentos (nunca ``shell=True``)
y cada ruta es un único elemento de la lista. Las esperas y los plazos usan ``ClockPort`` y
``SleeperPort``, así que se prueban sin esperar tiempo real.

``OcrWord.box_px`` conserva píxeles de la imagen; la conversión a puntos PDF
(``domain.ocr_geometry.px_to_pt``) la hace quien escribe la capa de texto.
"""
from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass
from typing import NamedTuple
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.file_store import FileStorePort
from application.ports.ocr_engine import (
    OcrAvailability,
    OcrLine,
    OcrPageResult,
    OcrUnavailableReason,
    OcrWord,
)
from application.ports.process import ProcessHandle, SubprocessRunnerPort
from application.ports.system import ClockPort, SleeperPort
from domain.config import AppConfig
from domain.errors import OcrPageError, OperationCancelledError
from domain.ocr_geometry import BoundingBox

LOGGER = logging.getLogger("foliopdf.ocr")

REQUIRED_LANGUAGES = ("spa", "eng")
TSV_COLUMNS = (
    "level",
    "page_num",
    "block_num",
    "par_num",
    "line_num",
    "word_num",
    "left",
    "top",
    "width",
    "height",
    "conf",
    "text",
)
WORD_LEVEL = 5
_LANGUAGES_PATTERN = re.compile(r"^[A-Za-z_]+(\+[A-Za-z_]+)*$")
_DRAIN_TIMEOUT_S = 1.0


@dataclass(frozen=True)
class _Outcome:
    exit_code: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    cancelled: bool = False


class TesseractOcrAdapter:
    """Implementa ``OcrEnginePort``."""

    def __init__(
        self,
        config: AppConfig,
        runner: SubprocessRunnerPort,
        clock: ClockPort,
        sleeper: SleeperPort,
        files: FileStorePort,
        *,
        poll_interval_s: float = 0.1,
    ) -> None:
        if poll_interval_s <= 0:
            raise ValueError("poll_interval_s debe ser positivo")
        self._config = config
        self._runner = runner
        self._clock = clock
        self._sleeper = sleeper
        self._files = files
        self._poll = poll_interval_s

    # --- Rutas ---------------------------------------------------------------------------

    def _executable(self) -> Path | None:
        raw = self._config.tesseract_path
        return Path(raw) if raw else None

    def _tessdata(self, executable: Path) -> Path:
        raw = self._config.tessdata_dir
        return Path(raw) if raw else executable.parent / "tessdata"

    # --- Disponibilidad ------------------------------------------------------------------

    def check_availability(self, timeout_s: float) -> OcrAvailability:
        executable = self._executable()
        if executable is None or not executable.is_file():
            return _unavailable(OcrUnavailableReason.NOT_INSTALLED)
        tessdata = self._tessdata(executable)
        for language in REQUIRED_LANGUAGES:
            if not _is_readable_non_empty(tessdata / f"{language}.traineddata"):
                return _unavailable(OcrUnavailableReason.LANGUAGE_MISSING)
        try:
            outcome = self._run([str(executable), "--version"], timeout_s, token=None)
        except OSError:
            return _unavailable(OcrUnavailableReason.CHECK_FAILED)
        if outcome.timed_out:
            return _unavailable(OcrUnavailableReason.CHECK_TIMEOUT)
        if outcome.exit_code != 0:
            return _unavailable(OcrUnavailableReason.CHECK_FAILED)
        return OcrAvailability(available=True)

    # --- Reconocimiento ------------------------------------------------------------------

    def recognize_page(
        self,
        png: bytes,
        page_index: int,
        dpi: int,
        languages: str,
        timeout_s: float,
        token: CancellationToken,
    ) -> OcrPageResult:
        page = page_index + 1
        executable = self._executable()
        if executable is None or not executable.is_file():
            raise self._page_error(page, "Tesseract no está instalado")
        if not _LANGUAGES_PATTERN.fullmatch(languages) or dpi <= 0:
            raise self._page_error(page, "parámetros de OCR no válidos")
        token.raise_if_cancelled()
        with self._files.make_ocr_temp(".png") as image:
            try:
                image.path.write_bytes(png)
            except OSError as error:
                raise self._page_error(page, "no se pudo escribir la imagen temporal") from error
            argv = [
                str(executable),
                str(image.path),
                "stdout",
                "-l",
                languages,
                "--dpi",
                str(dpi),
                "--tessdata-dir",
                str(self._tessdata(executable)),
                "tsv",
            ]
            try:
                outcome = self._run(argv, timeout_s, token=token)
            except OSError as error:
                raise self._page_error(page, "no se pudo iniciar Tesseract") from error
        if outcome.cancelled:
            raise OperationCancelledError
        if outcome.timed_out:
            raise self._page_error(page, f"tiempo agotado ({timeout_s:g} s)")
        if outcome.exit_code != 0:
            raise self._page_error(page, f"código de salida {outcome.exit_code}")
        try:
            parsed = parse_tsv(outcome.stdout.decode("utf-8", errors="replace"))
        except ValueError as error:
            raise self._page_error(page, "salida de OCR no válida") from error
        return OcrPageResult(
            page_index=page_index, dpi=dpi, words=parsed.words, lines=parsed.lines
        )

    def _page_error(self, page: int, cause: str) -> OcrPageError:
        # Solo número de página y causa técnica: nunca contenido del documento.
        LOGGER.warning("OCR fallido en la página %d: %s", page, cause)
        return OcrPageError(page, cause)

    # --- Ejecución con plazo y cancelación -----------------------------------------------

    def _run(
        self, argv: list[str], timeout_s: float, *, token: CancellationToken | None
    ) -> _Outcome:
        handle = self._runner.start(argv, cwd=None)
        started = self._clock.monotonic()
        try:
            while True:
                if token is not None and token.is_cancelled():
                    self._stop(handle)
                    return _Outcome(None, b"", b"", cancelled=True)
                remaining = timeout_s - (self._clock.monotonic() - started)
                if remaining <= 0:
                    self._stop(handle)
                    return _Outcome(None, b"", b"", timed_out=True)
                try:
                    # communicate vacía las tuberías mientras espera: un TSV grande no bloquea.
                    stdout, stderr = handle.communicate(None, min(self._poll, remaining))
                except subprocess.TimeoutExpired:
                    continue
                return _Outcome(handle.poll(), stdout, stderr)
        except BaseException:
            # Un fallo inesperado (ni plazo ni cancelación) no debe dejar Tesseract en marcha.
            if handle.poll() is None:
                self._stop(handle)
            raise

    def _stop(self, handle: ProcessHandle) -> None:
        """``terminate()``, espera hasta ``terminate_grace_s`` y, si sigue vivo, ``kill()``."""
        handle.terminate()
        deadline = self._clock.monotonic() + self._config.terminate_grace_s
        while handle.poll() is None:
            remaining = deadline - self._clock.monotonic()
            if remaining <= 1e-9:
                break
            self._sleeper.sleep(min(self._poll, remaining))
        if handle.poll() is None:
            handle.kill()
        try:
            handle.communicate(None, _DRAIN_TIMEOUT_S)  # recoge el proceso y cierra tuberías
        except (subprocess.TimeoutExpired, OSError):
            pass


def _unavailable(reason: OcrUnavailableReason) -> OcrAvailability:
    return OcrAvailability(available=False, reason=reason)


def _is_readable_non_empty(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return False
        with open(path, "rb") as handle:
            return len(handle.read(1)) == 1
    except OSError:
        return False


class ParsedTsv(NamedTuple):
    """Palabras y líneas de una página, ambas en orden de lectura y con cajas en píxeles."""

    words: tuple[OcrWord, ...]
    lines: tuple[OcrLine, ...]


def parse_tsv(text: str) -> ParsedTsv:
    """Convierte la salida ``tsv`` de Tesseract (12 columnas) en palabras y líneas.

    Solo cuentan las filas de nivel 5 (palabra) con texto no vacío. Las líneas agrupan esas
    palabras por ``(block_num, par_num, line_num)`` conservando su orden: el texto une las
    palabras con un espacio y la caja es el rectángulo que envuelve a todas. Lanza
    ``ValueError`` si la cabecera no es la esperada o una fila está mal formada.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or tuple(lines[0].rstrip("\r").split("\t")) != TSV_COLUMNS:
        raise ValueError("cabecera TSV inesperada")
    words: list[OcrWord] = []
    grouped: dict[tuple[int, int, int], list[OcrWord]] = {}
    for line in lines[1:]:
        columns = line.split("\t")
        if len(columns) != len(TSV_COLUMNS):
            raise ValueError("fila TSV con un número de columnas incorrecto")
        if int(columns[0]) != WORD_LEVEL:
            continue
        word_text = columns[11].strip()
        if not word_text:
            continue
        left, top = int(columns[6]), int(columns[7])
        width, height = int(columns[8]), int(columns[9])
        if left < 0 or top < 0 or width <= 0 or height <= 0:
            raise ValueError("caja TSV no válida")
        word = OcrWord(
            text=word_text,
            box_px=BoundingBox(left=left, top=top, right=left + width, bottom=top + height),
        )
        words.append(word)
        key = (int(columns[2]), int(columns[3]), int(columns[4]))
        grouped.setdefault(key, []).append(word)
    return ParsedTsv(tuple(words), tuple(_merge_line(members) for members in grouped.values()))


def _merge_line(words: list[OcrWord]) -> OcrLine:
    return OcrLine(
        text=" ".join(word.text for word in words),
        box_px=BoundingBox(
            left=min(word.box_px.left for word in words),
            top=min(word.box_px.top for word in words),
            right=max(word.box_px.right for word in words),
            bottom=max(word.box_px.bottom for word in words),
        ),
    )