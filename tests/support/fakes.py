"""Fakes en memoria de los puertos de ``application``. Solo para pruebas.

Todos registran sus llamadas en un ``CallLog`` (compartible) para comprobar el orden.
Ninguno toca el disco, la red, procesos reales ni el reloj real.
"""
from __future__ import annotations

import json
import subprocess
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.docx_converter import DocxConverterPort, docx_progress_units
from application.ports.feedback import DeliveryResult, DeliveryStatus, FeedbackPort
from application.ports.file_store import (
    CleanupReport,
    FileStorePort,
    InputFileStat,
    PendingTemp,
    PendingWrite,
)
from application.ports.image_converter import ImageConverterPort
from application.ports.ocr_engine import (
    OcrAvailability,
    OcrEnginePort,
    OcrPageResult,
    OcrWord,
)
from application.ports.pdf_engine import (
    PdfDocumentHandle,
    PdfEnginePort,
    PdfInfo,
    RenderedPage,
    TextLayerStyle,
)
from application.ports.process import ProcessHandle, SubprocessRunnerPort
from application.progress import ProgressCallback
from domain.compression import CompressionLevel
from domain.errors import (
    DestinationLockedError,
    EncryptedInsertNotAllowedError,
    FolioError,
    ImageDecodeError,
    InputUnreadableError,
    InsufficientSpaceError,
    NotAPdfError,
    OcrPageError,
    OperationCancelledError,
    PdfNotProtectedError,
    WrongPasswordError,
)
from domain.feedback import FeedbackMessage
from domain.images import ImageExportOptions
from domain.ocr_geometry import BoundingBox
from domain.page_numbers import PageNumberPlan
from domain.progress import ProgressUpdate
from domain.scan_policy import PageClass, PageMetrics
from domain.security import Password, ProtectPdfOptions
from domain.watermark import WatermarkPlan

PDF_HEADER = b"%PDF-"
TEMP_PREFIX = ".foliopdf-"
OCR_TEMP_PREFIX = "ocr-"


class CallLog:
    """Registro ordenado de llamadas, compartible entre varios fakes."""

    def __init__(self) -> None:
        self.entries: list[str] = []

    def add(self, entry: str) -> None:
        self.entries.append(entry)

    def names(self, prefix: str = "") -> list[str]:
        return [entry for entry in self.entries if entry.startswith(prefix)]


# --- Reloj, espera y cancelación ----------------------------------------------------


class FakeClock:
    """Reloj que solo avanza con ``advance``."""

    def __init__(self, start: float = 0.0) -> None:
        self._now = start

    def monotonic(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("el reloj no retrocede")
        self._now += seconds


class FakeSleeper:
    """No duerme: avanza el ``FakeClock`` y registra cada duración."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.clock.advance(seconds)


class CountdownToken:
    """Token determinista: deja pasar ``k`` checkpoints y cancela en el ``k + 1``.

    Cada ``raise_if_cancelled`` es un checkpoint. ``is_cancelled`` no consume checkpoints.
    """

    def __init__(self, k: int) -> None:
        if k < 0:
            raise ValueError("k no puede ser negativo")
        self.k = k
        self.checkpoints = 0

    def is_cancelled(self) -> bool:
        return self.checkpoints > self.k

    def raise_if_cancelled(self) -> None:
        self.checkpoints += 1
        if self.checkpoints > self.k:
            raise OperationCancelledError


# --- Subprocesos --------------------------------------------------------------------


@dataclass(frozen=True)
class ProcessScript:
    """Comportamiento de un subproceso simulado, medido con el reloj falso.

    ``duration_s``: segundos hasta terminar solo con ``exit_code``.
    ``terminate_delay_s``: segundos que tarda en salir tras ``terminate()``; ``None`` = lo ignora.
    ``kill()`` termina siempre al instante.
    """

    exit_code: int = 0
    duration_s: float = 0.0
    stdout: bytes = b""
    stderr: bytes = b""
    terminate_delay_s: float | None = 0.0


TERMINATED_EXIT_CODE = -15
KILLED_EXIT_CODE = -9


class FakeProcessHandle:
    def __init__(self, clock: FakeClock, script: ProcessScript, log: CallLog) -> None:
        self._clock = clock
        self._script = script
        self._log = log
        self._started = clock.monotonic()
        self._exit_at: float = self._started + script.duration_s
        self._exit_code: int = script.exit_code
        self.terminated = False
        self.killed = False

    def _elapsed_exit(self) -> bool:
        return self._clock.monotonic() >= self._exit_at

    def poll(self) -> int | None:
        return self._exit_code if self._elapsed_exit() else None

    def terminate(self) -> None:
        self._log.add("process.terminate")
        self.terminated = True
        delay = self._script.terminate_delay_s
        if delay is None or self._elapsed_exit():
            return
        self._exit_at = min(self._exit_at, self._clock.monotonic() + delay)
        if self._exit_at < self._started + self._script.duration_s:
            self._exit_code = TERMINATED_EXIT_CODE

    def kill(self) -> None:
        self._log.add("process.kill")
        self.killed = True
        if not self._elapsed_exit():
            self._exit_at = self._clock.monotonic()
            self._exit_code = KILLED_EXIT_CODE

    def communicate(self, input: bytes | None, timeout_s: float) -> tuple[bytes, bytes]:
        self._log.add("process.communicate")
        remaining = self._exit_at - self._clock.monotonic()
        if remaining > timeout_s:
            self._clock.advance(timeout_s)
            raise subprocess.TimeoutExpired("fake", timeout_s)
        if remaining > 0:
            self._clock.advance(remaining)
        return self._script.stdout, self._script.stderr


class FakeSubprocessRunner:
    """Registra cada ``argv`` como ``list[str]``. Usa los guiones en orden; el último se repite."""

    def __init__(
        self,
        clock: FakeClock,
        scripts: Sequence[ProcessScript] = (),
        log: CallLog | None = None,
    ) -> None:
        self.clock = clock
        self.scripts = list(scripts) or [ProcessScript()]
        self.log = log if log is not None else CallLog()
        self.calls: list[list[str]] = []
        self.cwds: list[Path | None] = []
        self.handles: list[FakeProcessHandle] = []

    def start(self, argv: Sequence[str], *, cwd: Path | None) -> ProcessHandle:
        self.log.add("process.start")
        self.calls.append(list(argv))
        self.cwds.append(cwd)
        index = min(len(self.handles), len(self.scripts) - 1)
        handle = FakeProcessHandle(self.clock, self.scripts[index], self.log)
        self.handles.append(handle)
        return handle


# --- Sistema de archivos --------------------------------------------------------------


class InMemoryPendingWrite:
    def __init__(self, store: InMemoryFileStore, dest: Path, temp: Path, *, is_dir: bool) -> None:
        self._store = store
        self._dest = dest
        self._temp = temp
        self._is_dir = is_dir
        self._done = False

    @property
    def temp_path(self) -> Path:
        return self._temp

    def commit(self, token: CancellationToken) -> Path:
        return self.commit_to(self._dest, token)

    def commit_to(self, new_dest: Path, token: CancellationToken) -> Path:
        self._store.log.add("store.commit")
        token.raise_if_cancelled()
        if self._store.locked_destinations and new_dest in self._store.locked_destinations:
            raise DestinationLockedError
        if self._is_dir:
            self._store.move_dir(self._temp, new_dest)
        else:
            self._store.files[new_dest] = self._store.files.pop(self._temp)
        self._store.journal.remove(self._temp)
        self._done = True
        return new_dest

    def discard(self) -> None:
        self._store.log.add("store.discard")
        if self._done:
            return
        if self._store.discard_failures_left > 0:
            self._store.discard_failures_left -= 1
            return
        self._store.delete_tree(self._temp)
        if self._temp in self._store.journal:
            self._store.journal.remove(self._temp)
        self._done = True

    def __enter__(self) -> PendingWrite:
        return self

    def __exit__(self, *exc: object) -> None:
        if not self._done:
            self.discard()


class InMemoryPendingTemp:
    def __init__(self, store: InMemoryFileStore, path: Path) -> None:
        self._store = store
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def __enter__(self) -> PendingTemp:
        return self

    def __exit__(self, *exc: object) -> None:
        self._store.log.add("store.ocr_temp_removed")
        self._store.files.pop(self._path, None)


class InMemoryFileStore:
    """Sistema de archivos en memoria con journal e inyección de fallos.

    Fallos configurables: ``locked_destinations`` (el commit lanza ``DestinationLockedError`` y
    deja el temporal intacto), ``free_bytes`` (``begin_write`` lanza ``InsufficientSpaceError``),
    ``unreadable`` (``stat_input`` lo marca ilegible) y ``discard_failures_left`` (los próximos
    descartes no borran y la ruta queda en el journal).
    """

    def __init__(
        self,
        log: CallLog | None = None,
        *,
        free_bytes: int | None = None,
        ocr_temp_dir: Path = Path("C:/FakeTemp"),
    ) -> None:
        self.log = log if log is not None else CallLog()
        self.files: dict[Path, bytes] = {}
        self.dirs: set[Path] = set()
        self.journal: list[Path] = []
        self.locked_destinations: set[Path] = set()
        self.unreadable: set[Path] = set()
        self.free_bytes = free_bytes
        self.discard_failures_left = 0
        self.ocr_temp_dir = ocr_temp_dir
        self._counter = 0

    # utilidades de prueba
    def put(self, path: Path, data: bytes) -> None:
        self.files[path] = data

    def write(self, path: Path, data: bytes) -> None:
        self.files[path] = data

    def leftover_temps(self) -> list[Path]:
        """Temporales (archivos o carpetas) que siguen existiendo."""
        paths = set(self.files) | self.dirs
        return sorted(
            p for p in paths if p.name.startswith((TEMP_PREFIX, OCR_TEMP_PREFIX))
            or any(parent.name.startswith(TEMP_PREFIX) for parent in p.parents)
        )

    def delete_tree(self, path: Path) -> None:
        for file in [f for f in self.files if f == path or path in f.parents]:
            del self.files[file]
        self.dirs = {d for d in self.dirs if d != path and path not in d.parents}

    def move_dir(self, src: Path, dst: Path) -> None:
        for file in [f for f in self.files if src in f.parents]:
            self.files[dst / file.relative_to(src)] = self.files.pop(file)
        self.dirs = {d for d in self.dirs if d != src and src not in d.parents}
        self.dirs.add(dst)

    def _next_temp(self, parent: Path, suffix: str) -> Path:
        self._counter += 1
        return parent / f"{TEMP_PREFIX}{self._counter}{suffix}"

    # FileStorePort
    def read_header(self, path: Path, n: int) -> bytes:
        self.log.add("store.read_header")
        if path in self.unreadable or path not in self.files:
            raise InputUnreadableError(path.name, "no se puede leer")
        return self.files[path][:n]

    def stat_input(self, path: Path) -> InputFileStat:
        self.log.add("store.stat_input")
        if path in self.files:
            return InputFileStat(
                exists=True,
                is_regular_file=True,
                is_readable=path not in self.unreadable,
                size_bytes=len(self.files[path]),
            )
        return InputFileStat(
            exists=path in self.dirs, is_regular_file=False, is_readable=False, size_bytes=0
        )

    def exists(self, path: Path) -> bool:
        return path in self.files or path in self.dirs

    def list_names(self, folder: Path) -> frozenset[str]:
        names = {p.name for p in self.files if p.parent == folder}
        names |= {d.name for d in self.dirs if d.parent == folder}
        return frozenset(names)

    def _check_space(self, estimated_bytes: int) -> None:
        if self.free_bytes is not None and estimated_bytes > self.free_bytes:
            raise InsufficientSpaceError(estimated_bytes)

    def begin_write(self, dest: Path, estimated_bytes: int) -> PendingWrite:
        self.log.add("store.begin_write")
        self._check_space(estimated_bytes)
        temp = self._next_temp(dest.parent, ".tmp")
        self.files[temp] = b""
        self.journal.append(temp)
        return InMemoryPendingWrite(self, dest, temp, is_dir=False)

    def begin_write_dir(self, final_dir: Path, estimated_bytes: int) -> PendingWrite:
        self.log.add("store.begin_write_dir")
        self._check_space(estimated_bytes)
        temp = self._next_temp(final_dir.parent, ".tmpdir")
        self.dirs.add(temp)
        self.journal.append(temp)
        return InMemoryPendingWrite(self, final_dir, temp, is_dir=True)

    def make_ocr_temp(self, suffix: str) -> PendingTemp:
        self.log.add("store.make_ocr_temp")
        self._counter += 1
        path = self.ocr_temp_dir / f"{OCR_TEMP_PREFIX}{self._counter}{suffix}"
        self.files[path] = b""
        return InMemoryPendingTemp(self, path)

    def make_scratch_temp(self, suffix: str) -> PendingTemp:
        self.log.add("store.make_scratch_temp")
        self._counter += 1
        path = self.ocr_temp_dir / f"estimate-{self._counter}{suffix}"
        self.files[path] = b""
        return InMemoryPendingTemp(self, path)

    def cleanup_orphans(self, budget_s: float) -> CleanupReport:
        self.log.add("store.cleanup_orphans")
        removed = 0
        for path in list(self.journal):
            self.delete_tree(path)
            self.journal.remove(path)
            removed += 1
        for path in [p for p in self.files if p.name.startswith(OCR_TEMP_PREFIX)]:
            del self.files[path]
            removed += 1
        return CleanupReport(removed=removed, failed=0, budget_exhausted=False)


# --- Motores ----------------------------------------------------------------------------


@dataclass(frozen=True)
class FakePage:
    """Página simulada. ``label`` identifica su origen para comprobar orden y contenido."""

    label: str
    rotation: int = 0
    page_class: PageClass = PageClass.TEXT
    has_text_layer: bool = False


def encode_pages(pages: Sequence[FakePage]) -> bytes:
    payload = [
        {"l": p.label, "r": p.rotation, "c": p.page_class.value, "t": p.has_text_layer}
        for p in pages
    ]
    return PDF_HEADER + b"FAKE\n" + json.dumps(payload).encode("utf-8")


def decode_pages(data: bytes) -> list[FakePage]:
    if not data.startswith(PDF_HEADER + b"FAKE\n"):
        raise ValueError("no es un PDF simulado")
    payload = json.loads(data[len(PDF_HEADER) + len(b"FAKE\n") :].decode("utf-8"))
    return [FakePage(d["l"], d["r"], PageClass(d["c"]), d["t"]) for d in payload]


def labeled_pages(name: str, count: int, page_class: PageClass = PageClass.TEXT) -> list[FakePage]:
    """``count`` páginas con etiquetas ``name#1`` ... ``name#count``."""
    return [FakePage(f"{name}#{i + 1}", page_class=page_class) for i in range(count)]


_METRICS_BY_CLASS = {
    PageClass.TEXT: PageMetrics(non_blank_chars=1000, raster_images=0),
    PageClass.SCANNED: PageMetrics(non_blank_chars=0, raster_images=1),
    PageClass.EMPTY: PageMetrics(non_blank_chars=0, raster_images=0),
}


class FakeDocumentHandle:
    def __init__(self, engine: FakePdfEngine, path: Path, pages: list[FakePage]) -> None:
        self.engine = engine
        self.path = path
        self.pages = pages
        self.closed = False
        self._owner: int | None = None

    @property
    def info(self) -> PdfInfo:
        return PdfInfo(
            page_count=len(self.pages),
            is_encrypted=False,
            needs_password=False,
            is_structurally_valid=True,
        )

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.engine.log.add("pdf.close")

    def __enter__(self) -> PdfDocumentHandle:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class FakePdfEngine:
    """Motor PDF simulado. Los documentos viven en ``files`` (``InMemoryFileStore``).

    ``add_document`` registra un documento; las escrituras (``extract_pages``, ``merge``,
    ``set_rotations``, ``overlay_text_layer``) dejan el resultado en ``dest`` dentro de ``files``.
    Detecta si un manejador lo usan dos hilos a la vez (``overlaps``).
    """

    def __init__(self, files: InMemoryFileStore | None = None, log: CallLog | None = None) -> None:
        self.files = files if files is not None else InMemoryFileStore(log)
        self.log = log if log is not None else self.files.log
        self.info_overrides: dict[Path, PdfInfo] = {}
        self.passwords: dict[Path, str] = {}
        """Contraseña (en claro, solo en pruebas) de cada documento cifrado simulado."""
        self.session: dict[Path, str] = {}
        self.protect_calls: list[tuple[Path, ProtectPdfOptions]] = []
        self.unlock_calls: list[Path] = []
        self.insert_calls: list[dict[int, list[tuple[Path, tuple[int, ...]]]]] = []
        self.insert_drops_a_page = False
        self.merge_selections: list[list[tuple[int, ...] | None] | None] = []
        self.page_number_plans: list[PageNumberPlan] = []
        self.watermark_plans: list[WatermarkPlan] = []
        self.opened: list[FakeDocumentHandle] = []
        self.compress_keeps_original = False
        self.custom_factor: Callable[[int], float] | None = None
        self.overlaps: list[str] = []
        self._lock = threading.Lock()
        self._busy: dict[int, int] = {}

    def add_document(self, path: Path, pages: Sequence[FakePage]) -> None:
        self.files.put(path, encode_pages(pages))

    def add_encrypted_document(self, path: Path, pages: Sequence[FakePage], password: str) -> None:
        self.add_document(path, pages)
        self.passwords[path] = password

    def read_pages(self, path: Path) -> list[FakePage]:
        return decode_pages(self.files.files[path])

    def _guard(self, doc: PdfDocumentHandle, what: str) -> _Guard:
        return _Guard(self, doc, what)

    def _handle(self, doc: PdfDocumentHandle) -> FakeDocumentHandle:
        assert isinstance(doc, FakeDocumentHandle)
        if doc.closed:
            raise ValueError("manejador cerrado")
        return doc

    # PdfEnginePort
    def inspect(self, path: Path, password: Password | None = None) -> PdfInfo:
        self.log.add("pdf.inspect")
        if path in self.info_overrides:
            return self.info_overrides[path]
        if path in self.passwords and self.files.files.get(path) is not None:
            given = password.reveal() if password is not None else self.session.get(path)
            pages = decode_pages(self.files.files[path])
            if given != self.passwords[path]:
                return PdfInfo(0, True, True, True)
            return PdfInfo(len(pages), True, False, True)
        data = self.files.files.get(path)
        if data is None:
            raise InputUnreadableError(path.name, "no existe")
        try:
            pages = decode_pages(data)
        except ValueError:
            raise NotAPdfError(path.name) from None
        return PdfInfo(len(pages), False, False, True)

    def open(self, path: Path) -> PdfDocumentHandle:
        self.log.add("pdf.open")
        self.inspect(path)
        handle = FakeDocumentHandle(self, path, self.read_pages(path))
        self.opened.append(handle)
        return handle

    def authenticate(self, path: Path, password: Password) -> bool:
        self.log.add("pdf.authenticate")
        if path not in self.passwords:
            return True
        if password.reveal() != self.passwords[path]:
            return False
        self.session[path] = password.reveal()
        return True

    def forget_password(self, path: Path | None = None) -> None:
        self.log.add("pdf.forget_password")
        if path is None:
            self.session.clear()
        else:
            self.session.pop(path, None)

    def protect(
        self,
        source: Path,
        dest: Path,
        options: ProtectPdfOptions,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        self.log.add("pdf.protect")
        self.protect_calls.append((source, options))
        for done, stage in enumerate(("Protegiendo", "Verificando"), start=1):
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(done, 2, stage))
        self.files.write(dest, self.files.files[source])

    def unlock(
        self,
        source: Path,
        dest: Path,
        password: Password | None,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        self.log.add("pdf.unlock")
        self.unlock_calls.append(source)
        if source not in self.passwords:
            raise PdfNotProtectedError(source.name)
        given = password.reveal() if password is not None else self.session.get(source)
        if given != self.passwords[source]:
            raise WrongPasswordError
        for done, stage in enumerate(("Quitando", "Verificando"), start=1):
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(done, 2, stage))
        self.files.write(dest, self.files.files[source])

    def page_metrics(self, doc: PdfDocumentHandle, page_index: int) -> PageMetrics:
        handle = self._handle(doc)
        with self._guard(doc, "page_metrics"):
            self.log.add(f"pdf.page_metrics:{page_index}")
            return _METRICS_BY_CLASS[handle.pages[page_index].page_class]

    def page_size_pt(self, doc: PdfDocumentHandle, page_index: int) -> tuple[float, float]:
        self._handle(doc).pages[page_index]
        with self._guard(doc, "page_size_pt"):
            return (595.0, 842.0)

    def page_rotation(self, doc: PdfDocumentHandle, page_index: int) -> int:
        with self._guard(doc, "page_rotation"):
            return self._handle(doc).pages[page_index].rotation

    def render_page(self, doc: PdfDocumentHandle, page_index: int, zoom_key: int) -> RenderedPage:
        self._handle(doc).pages[page_index]
        with self._guard(doc, "render_page"):
            self.log.add(f"pdf.render_page:{page_index}")
            return RenderedPage(page_index, zoom_key, 1, 1, b"\xff\xff\xff")

    def render_page_png(self, doc: PdfDocumentHandle, page_index: int, dpi: int) -> bytes:
        self._handle(doc).pages[page_index]
        with self._guard(doc, "render_page_png"):
            self.log.add(f"pdf.render_page_png:{page_index}")
            return f"PNG:{page_index}:{dpi}".encode("ascii")

    def extract_pages(
        self,
        doc: PdfDocumentHandle,
        indices: Sequence[int],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        handle = self._handle(doc)
        self.log.add("pdf.extract_pages")
        out: list[FakePage] = []
        with self._guard(doc, "extract_pages"):
            for done, index in enumerate(indices, start=1):
                token.raise_if_cancelled()
                out.append(handle.pages[index])
                progress(ProgressUpdate.of(done, len(indices), "Extrayendo páginas"))
        self.files.write(dest, encode_pages(out))

    def merge(
        self,
        sources: Sequence[Path],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
        *,
        page_selections: Sequence[Sequence[int] | None] | None = None,
    ) -> None:
        self.log.add("pdf.merge")
        self.merge_selections.append(
            None
            if page_selections is None
            else [None if chosen is None else tuple(chosen) for chosen in page_selections]
        )
        out: list[FakePage] = []
        for done, source in enumerate(sources, start=1):
            token.raise_if_cancelled()
            pages = self.read_pages(source)
            chosen = page_selections[done - 1] if page_selections is not None else None
            out.extend(pages if chosen is None else [pages[index] for index in chosen])
            progress(ProgressUpdate.of(done, len(sources), "Uniendo archivos"))
        self.files.write(dest, encode_pages(out))

    def insert_pages(
        self,
        doc: PdfDocumentHandle,
        insertions: Mapping[int, Sequence[tuple[Path, Sequence[int]]]],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        handle = self._handle(doc)
        self.log.add("pdf.insert_pages")
        self.insert_calls.append(
            {
                slot: [(path, tuple(indices)) for path, indices in parts]
                for slot, parts in insertions.items()
            }
        )
        base = len(handle.pages)
        total = base + sum(len(i) for parts in insertions.values() for _p, i in parts)
        out: list[FakePage] = []
        done = 0
        with self._guard(doc, "insert_pages"):
            for pos in range(base + 1):
                for path, indices in insertions.get(pos, ()):
                    token.raise_if_cancelled()
                    if path in self.passwords:
                        raise EncryptedInsertNotAllowedError(path.name)
                    pages = self.read_pages(path)
                    for index in indices:
                        token.raise_if_cancelled()
                        out.append(pages[index])
                        done += 1
                        progress(ProgressUpdate.of(done, total, "Insertando páginas"))
                if pos < base:
                    token.raise_if_cancelled()
                    out.append(handle.pages[pos])
                    done += 1
                    progress(ProgressUpdate.of(done, total, "Insertando páginas"))
        if self.insert_drops_a_page:
            out.pop()
        self.files.write(dest, encode_pages(out))
    def set_rotations(
        self,
        doc: PdfDocumentHandle,
        rotations: Mapping[int, int],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        handle = self._handle(doc)
        self.log.add("pdf.set_rotations")
        out = list(handle.pages)
        with self._guard(doc, "set_rotations"):
            for done, (index, angle) in enumerate(sorted(rotations.items()), start=1):
                token.raise_if_cancelled()
                out[index] = replace(out[index], rotation=angle)
                progress(ProgressUpdate.of(done, len(rotations), "Girando páginas"))
        self.files.write(dest, encode_pages(out))

    def overlay_text_layer(
        self,
        doc: PdfDocumentHandle,
        layers: Mapping[int, OcrPageResult],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
        style: TextLayerStyle = TextLayerStyle.INVISIBLE,
    ) -> None:
        handle = self._handle(doc)
        self.log.add("pdf.overlay_text_layer")
        out = list(handle.pages)
        with self._guard(doc, "overlay_text_layer"):
            for done, index in enumerate(sorted(layers), start=1):
                token.raise_if_cancelled()
                out[index] = replace(out[index], has_text_layer=True)  # idempotente
                progress(ProgressUpdate.of(done, len(layers), "Añadiendo texto"))
        self.files.write(dest, encode_pages(out))


    def compress(
        self,
        source: Path,
        dest: Path,
        level: CompressionLevel,
        progress: ProgressCallback,
        token: CancellationToken,
        custom_strength: int | None = None,
    ) -> None:
        """Escribe ``dest`` con una fracción del tamaño según el nivel; con ``compress_keeps_original``
        entrega una copia exacta (PDF que no se puede reducir)."""
        if custom_strength is not None:
            self.log.add("pdf.compress:CUSTOM")
            self.log.add(f"pdf.compress.strength:{custom_strength}")
        else:
            self.log.add(f"pdf.compress:{level.value}")
        data = self.files.files[source]
        for done, stage in enumerate(("Analizando imágenes", "Optimizando imágenes", "Guardando"), start=1):
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(done, 3, stage))
        if self.compress_keeps_original:
            self.files.write(dest, data)
        else:
            keep = {CompressionLevel.LOW: 0.8, CompressionLevel.MEDIUM: 0.5, CompressionLevel.HIGH: 0.25}
            if custom_strength is None:
                factor = keep[level]
            elif self.custom_factor is not None:
                factor = self.custom_factor(custom_strength)
            else:
                factor = 0.1
            self.files.write(dest, data[: max(1, int(len(data) * factor))])


    def add_page_numbers(
        self,
        doc: PdfDocumentHandle,
        plan: PageNumberPlan,
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        handle = self._handle(doc)
        self.log.add("pdf.add_page_numbers")
        self.page_number_plans.append(plan)
        with self._guard(doc, "add_page_numbers"):
            for done, stamp in enumerate(plan.stamps, start=1):
                token.raise_if_cancelled()
                progress(ProgressUpdate.of(done, len(plan.stamps), "Numerando páginas"))
        self.files.write(dest, encode_pages(handle.pages))

    def add_watermark(
        self,
        doc: PdfDocumentHandle,
        plan: WatermarkPlan,
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        handle = self._handle(doc)
        self.log.add("pdf.add_watermark")
        self.watermark_plans.append(plan)
        with self._guard(doc, "add_watermark"):
            for done, _index in enumerate(plan.pages, start=1):
                token.raise_if_cancelled()
                progress(ProgressUpdate.of(done, len(plan.pages), "Agregando marca de agua"))
        self.files.write(dest, encode_pages(handle.pages))


class _Guard:
    """Detecta el uso simultáneo de un manejador desde dos hilos."""

    def __init__(self, engine: FakePdfEngine, doc: PdfDocumentHandle, what: str) -> None:
        self._engine = engine
        self._key = id(doc)
        self._what = what

    def __enter__(self) -> None:
        with self._engine._lock:
            if self._engine._busy.get(self._key, 0) > 0:
                self._engine.overlaps.append(self._what)
            self._engine._busy[self._key] = self._engine._busy.get(self._key, 0) + 1

    def __exit__(self, *exc: object) -> None:
        with self._engine._lock:
            self._engine._busy[self._key] -= 1


class FakeOcrEngine:
    """OCR simulado. ``fail_pages`` son índices base 0 que lanzan ``OcrPageError``."""

    def __init__(
        self,
        log: CallLog | None = None,
        *,
        availability: OcrAvailability | None = None,
        fail_pages: frozenset[int] = frozenset(),
    ) -> None:
        self.log = log if log is not None else CallLog()
        self.availability = availability if availability is not None else OcrAvailability(True)
        self.fail_pages = fail_pages
        self.recognized: list[int] = []
        self.check_timeouts: list[float] = []
        self.page_calls: list[tuple[int, int, str, float]] = []

    def check_availability(self, timeout_s: float) -> OcrAvailability:
        self.log.add("ocr.check_availability")
        self.check_timeouts.append(timeout_s)
        return self.availability

    def recognize_page(
        self,
        png: bytes,
        page_index: int,
        dpi: int,
        languages: str,
        timeout_s: float,
        token: CancellationToken,
    ) -> OcrPageResult:
        token.raise_if_cancelled()
        self.log.add(f"ocr.recognize_page:{page_index}")
        self.page_calls.append((page_index, dpi, languages, timeout_s))
        if page_index in self.fail_pages:
            raise OcrPageError(page_index + 1, "fallo simulado")
        self.recognized.append(page_index)
        box = BoundingBox(left=0, top=0, right=10, bottom=10)
        return OcrPageResult(page_index, dpi, (OcrWord("texto", box),))


class FakeDocxConverter:
    def __init__(
        self,
        files: InMemoryFileStore,
        log: CallLog | None = None,
        *,
        error: FolioError | None = None,
    ) -> None:
        self.files = files
        self.log = log if log is not None else files.log
        self.error = error
        self.calls: list[tuple[Path, Path, tuple[int, ...]]] = []
        self.ocr_pages_calls: list[frozenset[int]] = []

    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        self.log.add("docx.convert")
        self.calls.append((source_pdf, dest, tuple(page_indices)))
        self.ocr_pages_calls.append(ocr_pages)
        if self.error is not None:
            raise self.error
        # Mismo reparto que el adaptador real: ``docx_progress_units`` unidades en total.
        units = docx_progress_units(len(page_indices))
        for done in range(1, units + 1):
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(done, units, "Convirtiendo a Word", done, units))
        self.files.write(dest, b"DOCX:" + ",".join(map(str, page_indices)).encode("ascii"))


class FakeImageConverter:
    """Conversor de imágenes. ``invalid`` son rutas que ``validate_images`` rechaza."""

    def __init__(
        self,
        files: InMemoryFileStore,
        log: CallLog | None = None,
        *,
        invalid: frozenset[Path] = frozenset(),
    ) -> None:
        self.files = files
        self.log = log if log is not None else files.log
        self.invalid = invalid
        self.exported: list[Path] = []

    def pdf_to_images(
        self,
        engine_doc: PdfDocumentHandle,
        indices: Sequence[int],
        options: ImageExportOptions,
        out_dir: Path,
        base_name: str,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> list[Path]:
        self.log.add("images.pdf_to_images")
        paths: list[Path] = []
        for done, index in enumerate(indices, start=1):
            token.raise_if_cancelled()
            path = out_dir / f"{base_name}_{index + 1:03d}.{options.format.value}"
            self.files.write(path, f"IMG:{index}".encode("ascii"))
            paths.append(path)
            progress(ProgressUpdate.of(done, len(indices), "Exportando imágenes"))
        self.exported.extend(paths)
        return paths

    def validate_images(self, paths: Sequence[Path]) -> None:
        self.log.add("images.validate_images")
        for path in paths:
            if path in self.invalid or path not in self.files.files:
                raise ImageDecodeError(path.name, "imagen no válida")

    def images_to_pdf(
        self,
        paths: Sequence[Path],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        self.log.add("images.images_to_pdf")
        pages: list[FakePage] = []
        for done, path in enumerate(paths, start=1):
            token.raise_if_cancelled()
            pages.append(FakePage(path.name))
            progress(ProgressUpdate.of(done, len(paths), "Creando PDF"))
        self.files.write(dest, encode_pages(pages))


class FakeFeedbackPort:
    def __init__(
        self, log: CallLog | None = None, status: DeliveryStatus = DeliveryStatus.OPENED
    ) -> None:
        self.log = log if log is not None else CallLog()
        self.status = status
        self.delivered: list[tuple[FeedbackMessage, str]] = []

    def deliver(self, message: FeedbackMessage, app_version: str) -> DeliveryResult:
        self.log.add("feedback.deliver")
        self.delivered.append((message, app_version))
        return DeliveryResult(self.status)


# --- Portapapeles, shell y URL ----------------------------------------------------------


class FakeClipboard:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.text: str | None = None

    def set_text(self, text: str) -> None:
        if self.fail:
            raise OSError("portapapeles no disponible")
        self.text = text


class FakeShellOpener:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.opened: list[Path] = []
        self.revealed: list[Path] = []

    def open_path(self, path: Path) -> None:
        if self.fail:
            raise OSError("no se pudo abrir")
        self.opened.append(path)

    def reveal_in_folder(self, path: Path) -> None:
        if self.fail:
            raise OSError("no se pudo abrir")
        self.revealed.append(path)


class FakeUrlOpener:
    def __init__(self, *, handled: bool = True) -> None:
        self.handled = handled
        self.urls: list[str] = []

    def open_url(self, url: str) -> bool:
        self.urls.append(url)
        return self.handled


def _conformance_check() -> None:
    """Falla en mypy si un fake deja de cumplir su puerto (no se ejecuta)."""
    clock = FakeClock()
    files = InMemoryFileStore()
    _: tuple[object, ...] = (
        FakeSubprocessRunner(clock),
        files,
        FakePdfEngine(files),
        FakeOcrEngine(),
        FakeDocxConverter(files),
        FakeImageConverter(files),
        FakeFeedbackPort(),
    )
    runner: SubprocessRunnerPort = FakeSubprocessRunner(clock)
    store: FileStorePort = files
    pdf: PdfEnginePort = FakePdfEngine(files)
    ocr: OcrEnginePort = FakeOcrEngine()
    docx: DocxConverterPort = FakeDocxConverter(files)
    images: ImageConverterPort = FakeImageConverter(files)
    feedback: FeedbackPort = FakeFeedbackPort()
    del runner, store, pdf, ocr, docx, images, feedback