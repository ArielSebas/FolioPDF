"""Controlador de operaciones: lanza los casos de uso en segundo plano y atiende sus desenlaces.

Los casos de uso nunca esperan al usuario: ante un conflicto de destino, un destino bloqueado
o un fallo de OCR devuelven un error tipado; aquí se muestra el diálogo correspondiente y,
según la decisión, se vuelve a lanzar el caso de uso con una petición modificada.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final, Protocol

from PySide6.QtCore import QObject

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.ports.file_store import FileStorePort, PendingTemp
from application.progress import ProgressCallback
from application.use_cases.add_page_numbers import AddPageNumbersUseCase, PageNumbersRequest
from application.use_cases.add_watermark import AddWatermarkUseCase, WatermarkRequest
from application.use_cases.analyze_scanned_pages import (
    AnalyzeScannedPages,
    ScanAnalysis,
    ScanAnalysisRequest,
)
from application.use_cases.common import OperationResult, ResultNotice, range_errors_with_total
from application.use_cases.compress_pdf import CompressPdfUseCase, CompressRequest
from application.use_cases.convert_to_epub import ConvertToEpub, EpubRequest
from application.use_cases.convert_to_markdown import ConvertToMarkdown, MarkdownRequest
from application.use_cases.convert_to_word import ConvertToWord, WordRequest
from application.use_cases.delete_pages import DeletePages
from application.use_cases.epub_to_pdf import EpubToPdf, EpubToPdfOutcome, EpubToPdfRequest
from application.use_cases.extract_pages import ExtractPages, PageSelectionRequest
from application.use_cases.images_to_pdf import ImagesToPdf, ImagesToPdfRequest
from application.use_cases.insert_pages import InsertPages, InsertPagesRequest
from application.use_cases.make_searchable import MakeSearchablePdf, SearchableRequest
from application.use_cases.markdown_to_pdf import (
    MarkdownToPdf,
    MarkdownToPdfOutcome,
    MarkdownToPdfRequest,
)
from application.use_cases.merge_pdfs import MergePdfs, MergeRequest
from application.use_cases.pdf_to_images import ImageExportRequest, PdfToImages
from application.use_cases.protect_pdf import ProtectPdfUseCase, ProtectRequest
from application.use_cases.rotate_pages import RotatePages, RotateRequest
from application.use_cases.send_feedback import CopyFeedback, SendFeedback
from application.use_cases.split_pdf import SplitPdf, SplitRequest
from application.use_cases.unlock_pdf import PdfProtection, UnlockPdfUseCase, UnlockRequest
from application.use_cases.validate_input import ValidateInputFile
from domain.compression import CompressionResult
from domain.epub_to_pdf import EpubToPdfOptions
from domain.errors import (
    EncryptedMergeNotAllowedError,
    ErrorCode,
    FolioError,
    NoScannedPagesError,
    PasswordProtectedError,
    UnexpectedError,
)
from domain.images import DEFAULT_JPG_QUALITY, ImageExportOptions, ImageFormat
from domain.markdown import MarkdownOptions
from domain.markdown_to_pdf import MarkdownToPdfOptions
from domain.ocr_selection import OcrFallback, OcrMode, OperationKind
from domain.operations import build_delete_plan, build_extract_plan, build_split_plan
from domain.page_range import parse_page_ranges
from domain.page_numbers import PageNumberOptions, PageNumberResult
from domain.paths import alternative_name, ensure_extension
from domain.security import Password, ProtectPdfOptions, ProtectPdfResult, UnlockPdfResult
from domain.watermark import WatermarkOptions, WatermarkResult
from ui import strings_es
from ui.compression_text import compression_summary
from ui.dialogs.compress_choice import CompressChoice
from ui.dialogs.conflict_dialog import ConflictChoice, LockedChoice
from ui.dialogs.epub_choice import EpubChoice
from ui.dialogs.insert_choice import InsertPagesChoice
from ui.dialogs.password_dialogs import PasswordVerifier
from ui.dialogs.markdown_choice import MarkdownChoice
from ui.dialogs.range_preview_dialog import PreviewDecision, PreviewMode
from ui.dialogs.unprotected_copy_dialog import UnprotectedCopyDecision
from ui.dialogs.searchable_choice import SearchableChoice
from ui.dialogs.word_choice import WordChoice
from ui.main_window import MainWindow
from ui.security_text import protect_summary
from ui.stamp_text import page_numbers_summary, watermark_summary
from ui.workers.operation_signals import ErrorInfo
from ui.workers.qt_operation_runner import OperationBusyError, OperationHandle, QtOperationRunner

_PDF: Final = ".pdf"
_DOCX: Final = ".docx"
_MARKDOWN: Final = ".md"
_EPUB: Final = ".epub"
_OCR_ERROR_CODES: Final = frozenset(
    {ErrorCode.OCR_UNAVAILABLE, ErrorCode.OCR_FAILED, ErrorCode.SEARCHABLE_NEEDS_OCR}
)
_COPIES_OF_OPEN_DOCUMENT: Final = frozenset(
    {
        OperationKind.SPLIT,
        OperationKind.EXTRACT,
        OperationKind.DELETE,
        OperationKind.ROTATE,
        OperationKind.TO_WORD,
        OperationKind.TO_MARKDOWN,
        OperationKind.TO_EPUB,
        OperationKind.MAKE_SEARCHABLE,
        OperationKind.TO_IMAGES,
        OperationKind.COMPRESS,
        OperationKind.NUMBER_PAGES,
        OperationKind.WATERMARK,
        OperationKind.INSERT_PAGES,
    }
)
"""Operaciones cuyo resultado es una copia del PDF abierto: si este tenía contraseña, la copia
no la conserva y la persona debe saberlo."""


class UseCases(Protocol):
    """Los casos de uso que el controlador necesita (``AppContainer`` los cumple)."""

    @property
    def merge(self) -> MergePdfs: ...
    @property
    def validate_input(self) -> ValidateInputFile: ...
    @property
    def extract(self) -> ExtractPages: ...
    @property
    def delete(self) -> DeletePages: ...
    @property
    def insert_pages(self) -> InsertPages: ...
    @property
    def split(self) -> SplitPdf: ...
    @property
    def rotate(self) -> RotatePages: ...
    @property
    def convert_to_word(self) -> ConvertToWord: ...
    @property
    def convert_to_markdown(self) -> ConvertToMarkdown: ...
    @property
    def convert_to_epub(self) -> ConvertToEpub: ...
    @property
    def epub_to_pdf(self) -> EpubToPdf: ...
    @property
    def analyze_scanned_pages(self) -> AnalyzeScannedPages: ...
    @property
    def make_searchable(self) -> MakeSearchablePdf: ...
    @property
    def pdf_to_images(self) -> PdfToImages: ...
    @property
    def images_to_pdf(self) -> ImagesToPdf: ...
    @property
    def markdown_to_pdf(self) -> MarkdownToPdf: ...
    @property
    def compress(self) -> CompressPdfUseCase: ...
    @property
    def protect(self) -> ProtectPdfUseCase: ...
    @property
    def unlock(self) -> UnlockPdfUseCase: ...
    @property
    def add_page_numbers(self) -> AddPageNumbersUseCase: ...
    @property
    def add_watermark(self) -> AddWatermarkUseCase: ...


@dataclass(frozen=True)
class FeedbackServices:
    send: SendFeedback
    copy: CopyFeedback
    app_version: str
    mail_configured: bool
    github_issues: bool = False


class Dialogs(Protocol):
    """Todo lo que el controlador pregunta a la persona (se sustituye por fakes en pruebas)."""

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None: ...
    def choose_folder(self, title: str, start: Path) -> Path | None: ...
    def pick_pdfs(self) -> list[Path]: ...
    def merge_file_pages(
        self, source: Path, total_pages: int, current_pages: tuple[int, ...] | None = None
    ) -> tuple[bool, tuple[int, ...] | None]: ...
    def images_for_pdf(self, preselected: list[Path]) -> list[Path] | None: ...
    def pick_markdown_file(self) -> Path | None: ...
    def markdown_to_pdf_options(self, source_name: str) -> MarkdownToPdfOptions | None: ...
    def pick_epub_file(self) -> Path | None: ...
    def epub_to_pdf_options(self, source_name: str) -> EpubToPdfOptions | None: ...
    def epub_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int]
    ) -> EpubChoice | None: ...
    def word_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int]
    ) -> WordChoice | None: ...
    def markdown_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int]
    ) -> MarkdownChoice | None: ...
    def image_options(self, total_pages: int) -> tuple[ImageExportOptions, str | None] | None: ...
    def searchable_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int] = ()
    ) -> SearchableChoice | None: ...
    def compress_options(
        self, source: Path, total_pages: int, size_bytes: int
    ) -> CompressChoice | None: ...
    def protect_options(self, source: Path, total_pages: int) -> ProtectPdfOptions | None: ...
    def page_number_options(self, source: Path, total_pages: int) -> PageNumberOptions | None: ...
    def watermark_options(self, source: Path, total_pages: int) -> WatermarkOptions | None: ...
    def insert_pages_options(
        self, total_pages: int, current_page: int
    ) -> InsertPagesChoice | None: ...
    def pick_protected_pdf(self) -> Path | None: ...
    def unlock_password(
        self, file_name: str, error: str, verify: PasswordVerifier | None = None
    ) -> Password | None: ...
    def conflict(self, file_name: str, alternative: str) -> ConflictChoice: ...
    def locked(self, message: str) -> LockedChoice: ...
    def ocr_fallback(self, operation: OperationKind, message: str) -> OcrFallback: ...
    def confirm(self, title: str, message: str) -> bool: ...
    def message(self, text: str) -> None: ...
    def info(self, text: str) -> None: ...
    def feedback(self, services: FeedbackServices) -> None: ...


def suggest_destination(source: Path, label: str, extension: str = _PDF) -> Path:
    """``<nombre> (<etiqueta>).<ext>`` junto al origen."""
    return source.with_name(f"{source.stem} ({label}){extension}")


def _epub_to_pdf_summary(pages: int, toc_entries: int) -> str:
    """Resumen de «EPUB a PDF»: páginas creadas e índice conservado (si lo había)."""
    text = strings_es.EpubToPdfDialog
    parts = [text.SUMMARY_PAGES_ONE if pages == 1 else text.SUMMARY_PAGES_MANY.format(count=pages)]
    if toc_entries == 1:
        parts.append(text.SUMMARY_TOC_ONE)
    elif toc_entries > 1:
        parts.append(text.SUMMARY_TOC_MANY.format(count=toc_entries))
    return " ".join(parts)


def split_range_texts(text: str) -> list[str]:
    """Un rango por cada coma: "1-3, 5" genera dos PDF. Vacío devuelve ``[""]`` para que el
    caso de uso explique que falta el rango."""
    parts = [part.strip() for part in text.split(",") if part.strip()]
    return parts or [""]


def _scratch_cleanup(temps: Sequence[PendingTemp]) -> Callable[[], None]:
    """Cierra (borra) cada temporal una sola vez; un fallo en uno no impide cerrar los demás."""
    remaining = list(temps)

    def cleanup() -> None:
        while remaining:
            temp = remaining.pop(0)
            try:
                temp.__exit__(None, None, None)
            except Exception:
                continue  # el arranque siguiente limpia lo que no se pudo borrar ahora

    return cleanup


@dataclass(frozen=True)
class _Pending:
    """Una operación lista para lanzar: tipo, petición inmutable y cómo ejecutarla."""

    kind: OperationKind
    request: Any
    execute: Callable[[Any, ProgressCallback, CancellationToken], object]
    cleanup: Callable[[], None] | None = None
    """Libera recursos de la operación (p. ej. capturas pegadas) al terminar definitivamente;
    los reintentos la conservan."""

    def changed(self, **changes: object) -> _Pending:
        return _Pending(self.kind, replace(self.request, **changes), self.execute, self.cleanup)

    def finish(self) -> None:
        if self.cleanup is not None:
            self.cleanup()

    @property
    def destination(self) -> Path | None:
        value = getattr(self.request, "destination", None)
        return value if isinstance(value, Path) else None

    def locked_paths(self) -> list[Path]:
        paths: list[Path] = []
        for name in ("source", "base_source", "destination", "output_parent"):
            value = getattr(self.request, name, None)
            if isinstance(value, Path):
                paths.append(value)
        for name in ("sources", "images"):
            values = getattr(self.request, name, None)
            if values is not None:
                paths.extend(values)
        for item in getattr(self.request, "items", None) or ():
            path = getattr(item, "path", None)
            if isinstance(path, Path):
                paths.append(path)
        return paths


class OperationController(QObject):
    """Implementa las acciones del Ribbon (``OperationActions`` de ``main_window``)."""

    def __init__(
        self,
        window: MainWindow,
        runner: QtOperationRunner,
        use_cases: UseCases,
        files: FileStorePort,
        feedback: FeedbackServices,
        dialogs: Dialogs,
        *,
        max_image_side_px: int | None = None,
        catalog: MessageCatalog | None = None,
    ) -> None:
        super().__init__(window)
        self._window = window
        self._runner = runner
        self._cases = use_cases
        self._files = files
        self._feedback = feedback
        self._dialogs = dialogs
        self._max_side = max_image_side_px
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._current: OperationHandle | None = None
        self._unprotected_copy = False
        self._unprotected_acknowledged: Path | None = None
        # El «No volver a avisar» vale solo para el documento actual y esta sesión.
        for name in ("document_opened", "document_closed"):
            signal = getattr(window, name, None)
            if signal is not None:
                signal.connect(self._forget_unprotected_acknowledgement)

    # -- estado -------------------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        return self._current is not None

    def shutdown(self) -> bool:
        """Cancela la operación activa y espera hasta el plazo del ejecutor (req. 12.11)."""
        return self._runner.shutdown()

    # -- aviso previo de copia sin contraseña -----------------------------------------------------

    def _forget_unprotected_acknowledgement(self, *_: object) -> None:
        self._unprotected_acknowledged = None

    def _proceed_with_unprotected_copy(self, source: Path) -> bool:
        """Con un PDF protegido abierto, avisa antes de crear un archivo sin contraseña.

        ``False`` si la persona cancela: el flujo se detiene sin abrir nada más. Si marca
        «No volver a avisar», no se vuelve a preguntar para este documento en la sesión.
        """
        if not self._window.document_protected or source == self._unprotected_acknowledged:
            return True
        ask = getattr(self._dialogs, "confirm_unprotected_copy", None)
        if ask is None:
            return True
        answer = ask(source.name)
        if isinstance(answer, tuple):
            answer = UnprotectedCopyDecision(bool(answer[0]), bool(answer[1]))
        elif not isinstance(answer, UnprotectedCopyDecision):
            return True  # dobles de prueba que responden a todo con ``None``
        if not answer.proceed:
            return False
        if answer.remember:
            self._unprotected_acknowledged = source
        return True

    def _ready_for_unprotected_copy(self, source: Path) -> bool:
        """Herramientas con su propio diálogo de opciones: sin otra operación en curso y con el
        aviso previo de copia sin contraseña aceptado."""
        if self._current is not None:
            self._dialogs.message(strings_es.Dialogs.OPERATION_BUSY)
            return False
        return self._proceed_with_unprotected_copy(source)

    # -- acciones del Ribbon -------------------------------------------------------------------

    def add_merge_files(self) -> None:
        self._window.merge_tab.add_files(self._dialogs.pick_pdfs())

    def merge(self, files: Sequence[Path]) -> None:
        sources = list(files)
        if not sources:
            return
        suggested = suggest_destination(sources[0], strings_es.FileDialogs.SUFFIX_MERGED)
        destination = self._ask_pdf_destination(suggested)
        if destination is None:
            return
        # Las páginas elegidas viven en las tarjetas: solo valen si la lista coincide con lo que se une.
        tab = self._window.merge_tab
        chosen = tab.page_selections() if tab.files() == sources else None
        selections = None if chosen is None or all(item is None for item in chosen) else chosen
        request = (
            MergeRequest(sources=sources, destination=destination)
            if selections is None
            else MergeRequest(sources=sources, destination=destination, page_selections=selections)
        )
        use_case = self._cases.merge
        self._start(
            _Pending(
                OperationKind.MERGE,
                request,
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def choose_merge_pages(self, row: int) -> None:
        """Deja elegir qué páginas de un PDF de la lista de «Unir» entran. Un PDF protegido no
        abre el selector: se explica que hay que usar antes «Quitar contraseña»."""
        tab = self._window.merge_tab
        files = tab.files()
        if not 0 <= row < len(files):
            return
        path = files[row]
        try:
            info = self._cases.validate_input.execute(path)
        except PasswordProtectedError:
            self._dialogs.message(self._catalog.message_for(EncryptedMergeNotAllowedError(path.name)))
            return
        except FolioError as error:
            self._dialogs.message(self._catalog.message_for(error))
            return
        if info.is_encrypted or info.uses_encryption:
            self._dialogs.message(self._catalog.message_for(EncryptedMergeNotAllowedError(path.name)))
            return
        accepted, pages = self._dialogs.merge_file_pages(
            path, info.page_count, tab.selection_at(row)
        )
        if accepted:
            tab.set_file_pages(row, pages, info.page_count)

    def split(self, range_text: str) -> None:
        source = self._window.document_path
        if source is None:
            return
        if not self._proceed_with_unprotected_copy(source):
            return
        texts = split_range_texts(range_text)
        plan = self._plan(lambda total: build_split_plan(texts, total))
        if plan is None:
            return
        blocks = self._preview_groups(source, plan.groups, PreviewMode.SPLIT)
        if blocks is None:
            return
        folder = self._dialogs.choose_folder(strings_es.FileDialogs.CHOOSE_FOLDER_TITLE, source.parent)
        if folder is None:
            return
        use_case = self._cases.split
        self._start(
            _Pending(
                OperationKind.SPLIT,
                SplitRequest(source=source, output_parent=folder, range_texts=texts, blocks=blocks),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def extract(self, range_text: str) -> None:
        source = self._window.document_path
        if source is None:
            return
        if not self._proceed_with_unprotected_copy(source):
            return
        plan = self._plan(lambda total: build_extract_plan(range_text, total))
        if plan is None:
            return
        chosen = self._preview_groups(source, [plan.indices], PreviewMode.EXTRACT)
        if chosen is None:
            return
        pages = chosen[0]
        destination = self._ask_pdf_destination(
            suggest_destination(source, strings_es.FileDialogs.SUFFIX_EXTRACTED)
        )
        if destination is None:
            return
        use_case = self._cases.extract
        self._start(
            _Pending(
                OperationKind.EXTRACT,
                PageSelectionRequest(
                    source=source, destination=destination, range_text=range_text, pages=pages
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def delete(self, range_text: str) -> None:
        source = self._window.document_path
        if source is None:
            return
        if not self._proceed_with_unprotected_copy(source):
            return
        plan = self._plan(lambda total: build_delete_plan(range_text, total))
        if plan is None or not self._preview(source, [plan.removed], PreviewMode.DELETE):
            return
        destination = self._ask_pdf_destination(
            suggest_destination(source, strings_es.FileDialogs.SUFFIX_DELETED)
        )
        if destination is None:
            return
        use_case = self._cases.delete
        self._start(
            _Pending(
                OperationKind.DELETE,
                PageSelectionRequest(source=source, destination=destination, range_text=range_text),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def rotate(self, range_text: str, angle: int) -> None:
        source = self._window.document_path
        if source is None:
            return
        if range_text and not self._range_is_valid(
            lambda total: parse_page_ranges(range_text, total)
        ):
            return
        if not self._proceed_with_unprotected_copy(source):
            return
        destination = self._ask_pdf_destination(
            suggest_destination(source, strings_es.FileDialogs.SUFFIX_ROTATED)
        )
        if destination is None:
            return
        use_case = self._cases.rotate
        self._start(
            _Pending(
                OperationKind.ROTATE,
                RotateRequest(
                    source=source,
                    destination=destination,
                    angle=angle,
                    range_text=range_text or None,
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def to_word(self) -> None:
        """Primero averigua (en segundo plano, cancelable) qué páginas son escaneadas; con ese
        dato abre el diálogo de opciones y, si la persona acepta, lanza la conversión."""
        self._analyze_scanned_then(strings_es.WordDialog.ANALYZING, self._ask_word_options)

    def to_markdown(self) -> None:
        """Mismo flujo en dos pasos que Word: análisis de escaneadas y luego el diálogo."""
        self._analyze_scanned_then(strings_es.MarkdownDialog.ANALYZING, self._ask_markdown_options)

    def _analyze_scanned_then(
        self, message: str, ask: Callable[[Path, ScanAnalysis], None]
    ) -> None:
        source = self._window.document_path
        if source is None:
            return
        if self._current is not None:
            self._dialogs.message(strings_es.Dialogs.OPERATION_BUSY)
            return
        if not self._proceed_with_unprotected_copy(source):
            return
        use_case = self._cases.analyze_scanned_pages
        self._window.begin_progress(message)
        self._window.set_operation_running(True)

        def job(progress: ProgressCallback, token: CancellationToken) -> object:
            return use_case.execute(ScanAnalysisRequest(source), progress, token)

        try:
            handle = self._runner.start(job, [source])
        except OperationBusyError:
            self._release_ui()
            self._dialogs.message(strings_es.Dialogs.OPERATION_BUSY)
            return
        self._current = handle
        self._window.progress_panel.bind(handle)
        signals = handle.signals
        signals.succeeded.connect(lambda result: self._on_scan_analyzed(handle, source, result, ask))
        signals.failed.connect(lambda info: self._on_scan_analysis_failed(handle, info))
        signals.cancelled.connect(lambda: self._on_scan_analysis_cancelled(handle))
        signals.finished.connect(lambda: self._on_finished(handle))

    def _on_scan_analyzed(
        self,
        handle: OperationHandle,
        source: Path,
        result: object,
        ask: Callable[[Path, ScanAnalysis], None] | None = None,
    ) -> None:
        if handle is not self._current:
            return
        self._release_ui()
        if isinstance(result, ScanAnalysis):
            (ask if ask is not None else self._ask_word_options)(source, result)

    def _on_scan_analysis_failed(self, handle: OperationHandle, info: ErrorInfo) -> None:
        if handle is not self._current:
            return
        self._release_ui()
        self._dialogs.message(info.message)

    def _on_scan_analysis_cancelled(self, handle: OperationHandle) -> None:
        if handle is self._current:
            self._release_ui()  # la persona cambió de idea antes de ver el diálogo

    def _ask_word_options(self, source: Path, analysis: ScanAnalysis) -> None:
        choice = self._dialogs.word_options(source, analysis.page_count, analysis.scanned_pages)
        if choice is None:
            return
        destination = self._ask_destination(
            strings_es.FileDialogs.SAVE_WORD_TITLE,
            source.with_suffix(_DOCX),
            strings_es.FileDialogs.WORD_FILTER,
            _DOCX,
        )
        if destination is None:
            return
        use_case = self._cases.convert_to_word
        self._start(
            _Pending(
                OperationKind.TO_WORD,
                WordRequest(
                    source=source,
                    destination=destination,
                    range_text=choice.range_text,
                    mode=choice.mode,
                    keep_as_image=choice.keep_as_image,
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def _ask_markdown_options(self, source: Path, analysis: ScanAnalysis) -> None:
        choice = self._dialogs.markdown_options(
            source, analysis.page_count, analysis.scanned_pages
        )
        if choice is None:
            return
        destination = self._ask_destination(
            strings_es.FileDialogs.SAVE_MARKDOWN_TITLE,
            source.with_suffix(_MARKDOWN),
            strings_es.FileDialogs.MARKDOWN_FILTER,
            _MARKDOWN,
        )
        if destination is None:
            return
        use_case = self._cases.convert_to_markdown
        self._start(
            _Pending(
                OperationKind.TO_MARKDOWN,
                MarkdownRequest(
                    source=source,
                    destination=destination,
                    range_text=choice.range_text,
                    mode=choice.mode,
                    skip_ocr_pages=choice.skip_ocr_pages,
                    options=MarkdownOptions(include_page_breaks=choice.include_page_breaks),
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def to_epub(self) -> None:
        """Mismo flujo en dos pasos que Markdown: análisis de escaneadas y luego el diálogo. El
        análisis ya espera a que no haya otra operación y pide el aviso de copia sin contraseña."""
        self._analyze_scanned_then(strings_es.EpubDialog.ANALYZING, self._ask_epub_options)

    def _ask_epub_options(self, source: Path, analysis: ScanAnalysis) -> None:
        choice = self._dialogs.epub_options(source, analysis.page_count, analysis.scanned_pages)
        if choice is None:
            return
        destination = self._ask_destination(
            strings_es.FileDialogs.SAVE_EPUB_TITLE,
            source.with_suffix(_EPUB),
            strings_es.FileDialogs.EPUB_FILTER,
            _EPUB,
        )
        if destination is None:
            return
        use_case = self._cases.convert_to_epub
        self._start(
            _Pending(
                OperationKind.TO_EPUB,
                EpubRequest(
                    source=source,
                    destination=destination,
                    range_text=choice.range_text,
                    mode=choice.mode,
                    skip_ocr_pages=choice.skip_ocr_pages,
                    options=choice.options,
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def from_epub(self) -> None:
        """Elige un ``.epub``, pide tamaño de página y de letra y crea un PDF nuevo. No necesita
        un PDF abierto."""
        if self._current is not None:
            self._dialogs.message(strings_es.Dialogs.OPERATION_BUSY)
            return
        source = self._dialogs.pick_epub_file()
        if source is None:
            return
        options = self._dialogs.epub_to_pdf_options(source.name)
        if options is None:
            return
        destination = self._ask_pdf_destination(source.with_suffix(_PDF))
        if destination is None:
            return
        use_case = self._cases.epub_to_pdf
        self._start(
            _Pending(
                OperationKind.FROM_EPUB,
                EpubToPdfRequest(source=source, destination=destination, options=options),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def make_searchable(self) -> None:
        """Primero analiza (en segundo plano, cancelable) qué páginas son escaneadas; con ese dato
        avisa de inmediato si no hay ninguna o abre el diálogo de opciones. Solo después pide el
        destino."""
        self._analyze_scanned_then(strings_es.SearchableDialog.ANALYZING, self._ask_searchable_options)

    def _ask_searchable_options(self, source: Path, analysis: ScanAnalysis) -> None:
        scanned = tuple(analysis.scanned_pages)
        range_text: str | None = None
        without_scanned = False
        if not scanned:
            if not self._confirm_no_scanned_pages():
                return
            without_scanned = True
        else:
            choice = self._dialogs.searchable_options(source, analysis.page_count, scanned)
            if choice is None:
                return
            range_text = choice.range_text
            if range_text is not None and not self._range_has_scanned(
                range_text, analysis.page_count, scanned
            ):
                if not self._confirm_no_scanned_pages():
                    return
                without_scanned = True
        destination = self._ask_pdf_destination(
            suggest_destination(source, strings_es.FileDialogs.SUFFIX_SEARCHABLE)
        )
        if destination is None:
            return
        use_case = self._cases.make_searchable
        self._start(
            _Pending(
                OperationKind.MAKE_SEARCHABLE,
                SearchableRequest(
                    source=source,
                    destination=destination,
                    range_text=range_text,
                    continue_without_scanned=without_scanned,
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def _confirm_no_scanned_pages(self) -> bool:
        """Aviso «Sin páginas escaneadas»: ``True`` si la persona prefiere continuar igual."""
        return self._dialogs.confirm(
            strings_es.FileDialogs.NO_SCANNED_TITLE,
            self._catalog.message_for(NoScannedPagesError()),
        )

    @staticmethod
    def _range_has_scanned(range_text: str, total_pages: int, scanned: Sequence[int]) -> bool:
        """Si el rango contiene alguna página escaneada (un rango inválido se deja pasar: el
        caso de uso lo explica)."""
        try:
            chosen = parse_page_ranges(range_text, total_pages)
        except FolioError:
            return True
        return bool(set(chosen) & set(scanned))

    def to_images(self) -> None:
        source = self._window.document_path
        if source is None:
            return
        if not self._proceed_with_unprotected_copy(source):
            return
        chosen = self._dialogs.image_options(self._window.total_pages)
        if chosen is None:
            return
        options, range_text = chosen
        folder = self._dialogs.choose_folder(strings_es.FileDialogs.CHOOSE_FOLDER_TITLE, source.parent)
        if folder is None:
            return
        use_case = self._cases.pdf_to_images
        self._start(
            _Pending(
                OperationKind.TO_IMAGES,
                ImageExportRequest(
                    source=source,
                    output_parent=folder,
                    range_text=range_text or None,
                    format=options.format,
                    quality=options.quality,
                    jpg_quality=options.jpg_quality if options.format is ImageFormat.JPG else DEFAULT_JPG_QUALITY,
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def from_images(self, preselected: Sequence[Path] = ()) -> None:
        images = self._dialogs.images_for_pdf(list(preselected))
        if not images:
            return
        suggested = images[0].with_name(f"{strings_es.FileDialogs.IMAGES_PDF_NAME}{_PDF}")
        destination = self._ask_pdf_destination(suggested)
        if destination is None:
            return
        use_case = self._cases.images_to_pdf
        self._start(
            _Pending(
                OperationKind.FROM_IMAGES,
                ImagesToPdfRequest(images=images, destination=destination),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def from_markdown(self) -> None:
        """Elige un ``.md``, pide tamaño y márgenes y crea un PDF nuevo. No necesita un PDF abierto."""
        if self._current is not None:
            self._dialogs.message(strings_es.Dialogs.OPERATION_BUSY)
            return
        source = self._dialogs.pick_markdown_file()
        if source is None:
            return
        options = self._dialogs.markdown_to_pdf_options(source.name)
        if options is None:
            return
        destination = self._ask_pdf_destination(source.with_suffix(_PDF))
        if destination is None:
            return
        use_case = self._cases.markdown_to_pdf
        self._start(
            _Pending(
                OperationKind.FROM_MARKDOWN,
                MarkdownToPdfRequest(source=source, destination=destination, options=options),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def compress(self) -> None:
        """Pide el nivel, el destino (``<nombre>_comprimido.pdf``) y comprime en segundo plano."""
        source = self._window.document_path
        if source is None:
            return
        if not self._ready_for_unprotected_copy(source):
            return
        size = self._files.stat_input(source).size_bytes
        choice = self._dialogs.compress_options(source, self._window.total_pages, size)
        if choice is None:
            return
        destination = self._ask_pdf_destination(
            source.with_name(f"{source.stem}{strings_es.FileDialogs.SUFFIX_COMPRESSED}{_PDF}")
        )
        if destination is None:
            return
        use_case = self._cases.compress
        self._start(
            _Pending(
                OperationKind.COMPRESS,
                CompressRequest(
                    source=source,
                    destination=destination,
                    level=choice.level,
                    custom_strength=choice.custom_strength,
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def protect(self) -> None:
        """Pide contraseña y permisos, el destino (``<nombre>_protegido.pdf``) y protege en
        segundo plano. El PDF original no cambia."""
        source = self._window.document_path
        if source is None:
            return
        options = self._dialogs.protect_options(source, self._window.total_pages)
        if options is None:
            return
        destination = self._ask_pdf_destination(
            source.with_name(f"{source.stem}{strings_es.FileDialogs.SUFFIX_PROTECTED}{_PDF}")
        )
        if destination is None:
            return
        use_case = self._cases.protect
        self._start(
            _Pending(
                OperationKind.PROTECT,
                ProtectRequest(source=source, destination=destination, options=options),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def number_pages(self) -> None:
        """Pide las opciones de numeración, el destino (``<nombre>_numerado.pdf``) y numera en
        segundo plano. El PDF original no cambia."""
        source = self._window.document_path
        if source is None:
            return
        if not self._ready_for_unprotected_copy(source):
            return
        options = self._dialogs.page_number_options(source, self._window.total_pages)
        if options is None:
            return
        destination = self._ask_pdf_destination(
            source.with_name(f"{source.stem}{strings_es.FileDialogs.SUFFIX_NUMBERED}{_PDF}")
        )
        if destination is None:
            return
        use_case = self._cases.add_page_numbers
        self._start(
            _Pending(
                OperationKind.NUMBER_PAGES,
                PageNumbersRequest(source=source, destination=destination, options=options),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def watermark(self) -> None:
        """Pide las opciones de la marca, el destino (``<nombre>_marca_agua.pdf``) y la agrega
        en segundo plano. El PDF original no cambia."""
        source = self._window.document_path
        if source is None:
            return
        if not self._ready_for_unprotected_copy(source):
            return
        options = self._dialogs.watermark_options(source, self._window.total_pages)
        if options is None:
            return
        destination = self._ask_pdf_destination(
            source.with_name(f"{source.stem}{strings_es.FileDialogs.SUFFIX_WATERMARKED}{_PDF}")
        )
        if destination is None:
            return
        use_case = self._cases.add_watermark
        self._start(
            _Pending(
                OperationKind.WATERMARK,
                WatermarkRequest(source=source, destination=destination, options=options),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def insert_pages(self) -> None:
        """Pide qué y dónde insertar, el destino (``<nombre> (insertado).pdf``) e inserta en
        segundo plano. El PDF original no cambia y la copia sale sin contraseña."""
        source = self._window.document_path
        if source is None:
            return
        if not self._ready_for_unprotected_copy(source):
            return
        choice = self._dialogs.insert_pages_options(
            self._window.total_pages, self._window.current_page
        )
        if choice is None:
            return
        cleanup = _scratch_cleanup(choice.scratch_temps)
        destination = self._ask_pdf_destination(
            suggest_destination(source, strings_es.FileDialogs.SUFFIX_INSERTED)
        )
        if destination is None:
            cleanup()
            return
        use_case = self._cases.insert_pages
        self._start(
            _Pending(
                OperationKind.INSERT_PAGES,
                InsertPagesRequest(
                    base_source=source,
                    items=choice.items,
                    placement=choice.placement,
                    destination=destination,
                    reference_page=choice.reference_page,
                ),
                lambda request, progress, token: use_case.execute(request, progress, token),
                cleanup,
            )
        )

    def unlock(self) -> None:
        """Quita la contraseña a una copia. Con un PDF protegido abierto lo usa directamente
        (ya se abrió con su contraseña); si no, deja elegir el archivo y pide la contraseña."""
        window = self._window
        source = window.document_path if window.document_protected else None
        password: Password | None = None
        if source is None:
            source = self._dialogs.pick_protected_pdf()
            if source is None:
                return
            proceed, password = self._password_to_unlock(source)
            if not proceed:
                return
        destination = self._ask_pdf_destination(
            source.with_name(f"{source.stem}{strings_es.FileDialogs.SUFFIX_UNLOCKED}{_PDF}")
        )
        if destination is None:
            return
        use_case = self._cases.unlock
        self._start(
            _Pending(
                OperationKind.UNLOCK,
                UnlockRequest(source=source, destination=destination, password=password),
                lambda request, progress, token: use_case.execute(request, progress, token),
            )
        )

    def _password_to_unlock(self, source: Path) -> tuple[bool, Password | None]:
        """Para un PDF elegido en el selector: ``(seguir, contraseña)``. No se sigue si la
        persona cancela, si el PDF no tiene contraseña o no se puede leer (ya se avisó)."""
        try:
            protection = self._cases.unlock.protection_of(source)
        except FolioError as error:
            self._dialogs.message(self._catalog.message_for(error))
            return False, None
        except Exception:
            self._dialogs.message(self._catalog.message_for(UnexpectedError()))
            return False, None
        if protection is PdfProtection.NOT_PROTECTED:
            self._dialogs.message(
                self._catalog.message(ErrorCode.PDF_NOT_PROTECTED, {"name": source.name})
            )
            return False, None
        if protection is PdfProtection.OPEN_IN_SESSION:
            return True, None
        asked = self._dialogs.unlock_password(source.name, "", self._password_checker(source))
        return (asked is not None), asked

    def _password_checker(self, source: Path) -> PasswordVerifier:
        """Verificador para el diálogo: una clave que no sirve se explica dentro del mismo
        diálogo, antes de pedir dónde guardar. No registra ni conserva la contraseña."""

        def check(password: Password) -> str | None:
            try:
                self._cases.unlock.check_password(source, password)
            except FolioError as error:
                return self._catalog.message_for(error)
            except Exception:
                return self._catalog.message_for(UnexpectedError())
            return None

        return check

    def feedback(self) -> None:
        self._dialogs.feedback(self._feedback)

    # -- preparación --------------------------------------------------------------------------

    def _ask_pdf_destination(self, suggested: Path) -> Path | None:
        return self._ask_destination(
            strings_es.FileDialogs.SAVE_PDF_TITLE,
            suggested,
            strings_es.FileDialogs.PDF_FILTER,
            _PDF,
        )

    def _ask_destination(
        self, title: str, suggested: Path, file_filter: str, extension: str
    ) -> Path | None:
        """Pide dónde guardar. El nombre siempre termina en ``extension``: lo que se escriba sin
        ella, o con otra (``.bat``), recibe la extensión correcta al final."""
        chosen = self._dialogs.save_file(title, suggested, file_filter)
        if chosen is None:
            return None
        return Path(ensure_extension(str(chosen), extension))

    def _plan[T](self, build: Callable[[int], T]) -> T | None:
        """Plan del dominio para el rango, o ``None`` tras mostrar el motivo del rechazo."""
        total = self._window.total_pages
        try:
            with range_errors_with_total(total):
                return build(total)
        except FolioError as error:
            self._dialogs.message(self._catalog.message_for(error))
            return None

    def _preview(
        self, source: Path, groups: Sequence[Sequence[int]], mode: PreviewMode
    ) -> bool:
        """Confirmación visual si los diálogos la ofrecen (los falsos de las pruebas, no)."""
        preview = getattr(self._dialogs, "range_preview", None)
        if preview is None:
            return True
        return bool(preview(source, groups, mode, self._window.total_pages))

    def _preview_groups(
        self, source: Path, groups: Sequence[Sequence[int]], mode: PreviewMode
    ) -> tuple[tuple[int, ...], ...] | None:
        """Vista previa con reordenamiento: devuelve los grupos finales (en el orden que dejó
        la persona) o ``None`` si cancela. Con diálogos sin esta variante se usa la
        confirmación simple y los grupos quedan como estaban."""
        decide = getattr(self._dialogs, "range_preview_decision", None)
        decision = decide(source, groups, mode, self._window.total_pages) if decide else None
        if isinstance(decision, PreviewDecision):
            return decision.groups if decision.accepted else None
        if not self._preview(source, groups, mode):
            return None
        return tuple(tuple(group) for group in groups)

    def _range_is_valid(self, check: Callable[[int], object]) -> bool:
        """Comprueba el rango con el dominio antes de pedir el destino (mensaje inmediato)."""
        total = self._window.total_pages
        try:
            with range_errors_with_total(total):
                check(total)
        except FolioError as error:
            self._dialogs.message(self._catalog.message_for(error))
            return False
        return True

    # -- ejecución -----------------------------------------------------------------------------

    def _start(self, pending: _Pending) -> None:
        if self._current is not None:
            self._dialogs.message(strings_es.Dialogs.OPERATION_BUSY)
            pending.finish()
            return
        self._launch(pending)

    def _launch(self, pending: _Pending) -> None:
        """Muestra el progreso de inmediato y lanza el trabajo (req. 12.1)."""
        self._window.begin_progress(strings_es.Dialogs.PROGRESS_STARTING)
        self._window.set_operation_running(True)
        origin = getattr(pending.request, "source", None) or getattr(
            pending.request, "base_source", None
        )
        self._unprotected_copy = (
            pending.kind in _COPIES_OF_OPEN_DOCUMENT
            and self._window.document_protected
            and origin == self._window.document_path
        )

        def job(progress: ProgressCallback, token: CancellationToken) -> object:
            return pending.execute(pending.request, progress, token)

        try:
            handle = self._runner.start(job, pending.locked_paths())
        except OperationBusyError:
            self._release_ui()
            self._dialogs.message(strings_es.Dialogs.OPERATION_BUSY)
            pending.finish()
            return
        self._current = handle
        self._window.progress_panel.bind(handle)
        signals = handle.signals
        signals.succeeded.connect(lambda result: self._on_succeeded(handle, result, pending))
        signals.failed.connect(lambda info: self._on_failed(handle, pending, info))
        signals.cancelled.connect(lambda: self._on_cancelled(handle, pending))
        signals.finished.connect(lambda: self._on_finished(handle))

    def _release_ui(self) -> None:
        self._current = None
        self._window.end_progress()
        self._window.set_operation_running(False)

    def _on_finished(self, handle: OperationHandle) -> None:
        if handle is self._current:  # una repetición ya sustituyó a esta operación
            self._release_ui()

    def _on_succeeded(
        self, handle: OperationHandle, result: object, pending: _Pending | None = None
    ) -> None:
        if handle is not self._current:
            return
        try:
            self._show_success(result)
            if pending is not None and pending.kind is OperationKind.MERGE:
                mark_saved = getattr(self._window, "mark_merge_saved", None)
                if mark_saved is not None:
                    mark_saved()  # cerrar justo después de unir no debe avisar
        finally:
            if pending is not None:
                pending.finish()

    def _show_success(self, result: object) -> None:
        self._release_ui()
        extra = (ResultNotice.PROTECTION_NOT_KEPT,) if self._unprotected_copy else ()
        if isinstance(result, EpubToPdfOutcome):
            self._window.show_result(
                result.result.outputs,
                result.result.notices,
                _epub_to_pdf_summary(result.result.page_counts[0], result.toc_entries),
            )
        elif isinstance(result, MarkdownToPdfOutcome):
            text = strings_es.MarkdownToPdfDialog
            skipped = result.skipped_images
            summary = (
                None
                if skipped < 1
                else text.SKIPPED_IMAGES_ONE
                if skipped == 1
                else text.SKIPPED_IMAGES_MANY.format(count=skipped)
            )
            self._window.show_result(result.result.outputs, result.result.notices, summary)
        elif isinstance(result, OperationResult):
            notices = tuple(dict.fromkeys((*result.notices, *extra)))  # sin avisos repetidos
            self._window.show_result(result.outputs, notices)
        elif isinstance(result, CompressionResult):
            self._window.show_result((result.output_path,), extra, compression_summary(result))
        elif isinstance(result, PageNumberResult):
            self._window.show_result((result.output_path,), extra, page_numbers_summary(result))
        elif isinstance(result, WatermarkResult):
            self._window.show_result((result.output_path,), extra, watermark_summary(result))
        elif isinstance(result, ProtectPdfResult):
            self._window.show_result((result.output_path,), (), protect_summary(result))
        elif isinstance(result, UnlockPdfResult):
            self._window.show_result(
                (result.output_path,), (), strings_es.PasswordPrompt.UNLOCK_SUMMARY
            )

    def _on_cancelled(self, handle: OperationHandle, pending: _Pending | None = None) -> None:
        if handle is not self._current:
            return
        self._release_ui()
        try:
            self._dialogs.info(strings_es.Dialogs.OPERATION_CANCELLED)
        finally:
            if pending is not None:
                pending.finish()

    def _on_failed(self, handle: OperationHandle, pending: _Pending, info: ErrorInfo) -> None:
        if handle is not self._current:
            return
        self._release_ui()
        try:
            retry = self._decide(pending, info)
        except BaseException:
            pending.finish()
            raise
        if retry is not None:
            self._launch(retry)
        else:
            pending.finish()

    # -- decisiones ante errores tipados ---------------------------------------------------------

    def _decide(self, pending: _Pending, info: ErrorInfo) -> _Pending | None:
        """Devuelve la petición a relanzar o ``None`` si no hay nada más que hacer."""
        code = info.code
        destination = pending.destination
        if code is ErrorCode.DESTINATION_EXISTS and destination is not None:
            return self._on_conflict(pending, destination)
        if code is ErrorCode.DESTINATION_LOCKED and destination is not None:
            return self._on_locked(pending, info)
        if code is ErrorCode.DESTINATION_IS_SOURCE and destination is not None:
            self._dialogs.message(info.message)
            return self._with_new_destination(pending, destination)
        if code in _OCR_ERROR_CODES:
            return self._on_ocr_problem(pending, info)
        if code is ErrorCode.PASSWORD_WRONG and pending.kind is OperationKind.UNLOCK:
            return self._on_wrong_password(pending, info)
        if code is ErrorCode.NO_SCANNED_PAGES:
            if self._dialogs.confirm(strings_es.FileDialogs.NO_SCANNED_TITLE, info.message):
                return pending.changed(continue_without_scanned=True)
            return None
        self._dialogs.message(info.message)
        return None

    def _on_wrong_password(self, pending: _Pending, info: ErrorInfo) -> _Pending | None:
        """Contraseña incorrecta al quitar: se vuelve a pedir explicando el fallo, o se cancela."""
        request = pending.request
        if not isinstance(request, UnlockRequest):
            return None
        name = request.source.name
        again = self._dialogs.unlock_password(
            name, info.message, self._password_checker(request.source)
        )
        return pending.changed(password=again) if again is not None else None

    def _on_conflict(self, pending: _Pending, destination: Path) -> _Pending | None:
        existing = self._files.list_names(destination.parent)
        alternative = alternative_name(destination.name, existing)
        choice = self._dialogs.conflict(destination.name, alternative)
        if choice is ConflictChoice.REPLACE:
            return pending.changed(overwrite=True)
        if choice is ConflictChoice.USE_ALTERNATIVE:
            return pending.changed(destination=destination.with_name(alternative), overwrite=False)
        return None

    def _on_locked(self, pending: _Pending, info: ErrorInfo) -> _Pending | None:
        choice = self._dialogs.locked(info.message)
        if choice is LockedChoice.RETRY:
            return pending
        if choice is LockedChoice.CHOOSE_OTHER_NAME and pending.destination is not None:
            return self._with_new_destination(pending, pending.destination)
        return None

    def _with_new_destination(self, pending: _Pending, current: Path) -> _Pending | None:
        extension = current.suffix.lower()
        if extension == _DOCX:
            title = strings_es.FileDialogs.SAVE_WORD_TITLE
            file_filter = strings_es.FileDialogs.WORD_FILTER
        elif extension == _MARKDOWN:
            title = strings_es.FileDialogs.SAVE_MARKDOWN_TITLE
            file_filter = strings_es.FileDialogs.MARKDOWN_FILTER
        elif extension == _EPUB:
            title = strings_es.FileDialogs.SAVE_EPUB_TITLE
            file_filter = strings_es.FileDialogs.EPUB_FILTER
        else:
            extension = _PDF
            title = strings_es.FileDialogs.SAVE_PDF_TITLE
            file_filter = strings_es.FileDialogs.PDF_FILTER
        chosen = self._ask_destination(title, current, file_filter, extension)
        if chosen is None:
            return None
        return pending.changed(destination=chosen, overwrite=False)

    def _on_ocr_problem(self, pending: _Pending, info: ErrorInfo) -> _Pending | None:
        choice = self._dialogs.ocr_fallback(pending.kind, info.message)
        if choice is OcrFallback.CONTINUE_WITHOUT_OCR and pending.kind in (
            OperationKind.TO_WORD,
            OperationKind.TO_MARKDOWN,
            OperationKind.TO_EPUB,
        ):
            return pending.changed(mode=OcrMode.DISABLED, completed_without_ocr=True)
        return None
