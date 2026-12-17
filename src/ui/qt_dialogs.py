"""Implementación de ``Dialogs`` con los diálogos reales de Qt."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.progress import ProgressCallback
from application.ports.file_store import FileStorePort
from application.ports.pdf_engine import PdfEnginePort, PdfInfo
from application.use_cases.estimate_compression import (
    EstimatePdfCompressionUseCase,
    EstimateRequest,
    FindTargetStrengthUseCase,
    TargetRequest,
)
from domain.compression import CompressionEstimate, TargetSearchResult
from domain.config import (
    DEFAULT_MAX_IMAGE_PIXELS,
    DEFAULT_MAX_IMAGE_SIDE_PX,
    DEFAULT_MAX_PAGES,
    AppConfig,
)
from domain.epub_to_pdf import EpubToPdfOptions
from domain.images import ImageExportOptions
from domain.markdown_to_pdf import MarkdownToPdfOptions
from domain.ocr_selection import OcrFallback, OperationKind
from domain.page_numbers import PageNumberOptions
from domain.security import Password, ProtectPdfOptions
from domain.watermark import WatermarkOptions
from ui import strings_es
from ui.dialogs.compress_choice import CompressChoice
from ui.dialogs.compress_options_dialog import CompressOptionsDialog
from ui.dialogs.conflict_dialog import ConflictChoice, ConflictDialog, LockedChoice, LockedDialog
from ui.dialogs.feedback_dialog import FeedbackDialog
from ui.dialogs.image_export_dialog import ImageExportDialog
from ui.dialogs.insert_choice import InsertPagesChoice
from ui.dialogs.insert_pages_dialog import InsertPagesDialog, PdfPagesDialog
from ui.dialogs.images_to_pdf_dialog import ImagesToPdfDialog
from ui.dialogs.message_box import show_error, show_info
from ui.dialogs.ocr_unavailable_dialog import OcrUnavailableDialog
from ui.dialogs.page_numbers_dialog import PageNumbersDialog
from ui.dialogs.markdown_choice import MarkdownChoice
from ui.dialogs.markdown_options_dialog import MarkdownOptionsDialog
from ui.dialogs.epub_choice import EpubChoice
from ui.dialogs.epub_to_pdf_dialog import EpubToPdfDialog
from ui.dialogs.markdown_to_pdf_dialog import MarkdownToPdfDialog
from ui.dialogs.pdf_to_epub_dialog import PdfToEpubDialog
from ui.dialogs.password_dialogs import PasswordVerifier, UnlockPdfDialog
from ui.dialogs.protect_pdf_dialog import ProtectPdfDialog
from ui.dialogs.range_preview_dialog import PreviewDecision, PreviewMode, RangePreviewDialog
from ui.dialogs.searchable_choice import SearchableChoice
from ui.dialogs.searchable_options_dialog import SearchableOptionsDialog
from ui.dialogs.unprotected_copy_dialog import UnprotectedCopyDecision, UnprotectedCopyDialog
from ui.dialogs.word_choice import WordChoice
from ui.dialogs.watermark_dialog import WatermarkDialog
from ui.dialogs.word_options_dialog import WordOptionsDialog
from ui.operation_controller import FeedbackServices
from ui.workers.estimate_runner import ProgressCompressionEstimator, ProgressTargetSearcher
from ui.widgets.image_list_widget import DEFAULT_MAX_IMAGES


DEFAULT_MAX_IMAGE_BYTES = AppConfig().max_image_bytes


def _dispose(dialog: QWidget) -> None:
    """Destruye el diálogo en el hilo de la interfaz en cuanto vuelva el bucle de eventos.

    Sin esto, el diálogo cerrado queda vivo (lo retiene su padre) y sus envoltorios de Python
    acaban en la recolección de ciclos, que no debe tocar widgets fuera del hilo de la UI.
    """
    dialog.deleteLater()


class QtDialogs:
    def __init__(
        self,
        parent: QWidget,
        catalog: MessageCatalog | None = None,
        *,
        max_image_side_px: int | None = None,
        max_images: int = DEFAULT_MAX_IMAGES,
        pdf_engine: PdfEnginePort | None = None,
        selected_pages: Callable[[], Sequence[int]] | None = None,
        document_path: Callable[[], Path | None] | None = None,
        estimate_compression: EstimatePdfCompressionUseCase | None = None,
        find_target_strength: FindTargetStrengthUseCase | None = None,
        max_pages: int = DEFAULT_MAX_PAGES,
        max_image_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
        max_image_pixels: int = DEFAULT_MAX_IMAGE_PIXELS,
        validate_pdf: Callable[[Path], PdfInfo] | None = None,
        files: FileStorePort | None = None,
    ) -> None:
        self._estimate_compression = estimate_compression
        self._find_target = find_target_strength
        self._parent = parent
        self._selected_pages = selected_pages
        self._document_path = document_path
        self._engine = pdf_engine
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._max_side = max_image_side_px
        self._max_images = max_images
        self._max_pages = max_pages
        self._max_image_bytes = max_image_bytes
        self._max_image_pixels = max_image_pixels
        self._validate_pdf = validate_pdf
        self._files = files

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        # Sin confirmación propia de Qt: el aviso de "ya existe" lo gestiona ``ConflictDialog``.
        selected, _ = QFileDialog.getSaveFileName(
            self._parent,
            title,
            str(suggested),
            file_filter,
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        return Path(selected) if selected else None

    def choose_folder(self, title: str, start: Path) -> Path | None:
        selected = QFileDialog.getExistingDirectory(self._parent, title, str(start))
        return Path(selected) if selected else None

    def insert_pages_options(self, total_pages: int, current_page: int) -> InsertPagesChoice | None:
        """Diálogo «Insertar páginas». Sin motor PDF, validador o almacén no hay nada que mostrar."""
        if self._engine is None or self._validate_pdf is None or self._files is None:
            return None
        dialog = InsertPagesDialog(
            total_pages,
            current_page,
            max_pages=self._max_pages,
            max_images=self._max_images,
            max_image_bytes=self._max_image_bytes,
            max_image_side_px=(
                self._max_side if self._max_side is not None else DEFAULT_MAX_IMAGE_SIDE_PX
            ),
            max_image_pixels=self._max_image_pixels,
            pdf_engine=self._engine,
            validate_pdf=self._validate_pdf,
            files=self._files,
            catalog=self._catalog,
            parent=self._parent,
        )
        try:
            return dialog.choice() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def merge_file_pages(
        self, source: Path, total_pages: int, current_pages: tuple[int, ...] | None = None
    ) -> tuple[bool, tuple[int, ...] | None]:
        """Elige qué páginas de un PDF de «Unir» entran. Devuelve ``(aceptó, páginas)``: con
        ``aceptó`` falso no cambia nada; ``páginas`` es ``None`` cuando entran todas."""
        dialog = PdfPagesDialog(
            source.name,
            total_pages,
            current_pages,
            engine=self._engine,
            source=source,
            catalog=self._catalog,
            parent=self._parent,
        )
        try:
            if dialog.exec():
                return True, dialog.selected_pages()
            return False, None
        finally:
            _dispose(dialog)

    def pick_pdfs(self) -> list[Path]:
        selected, _ = QFileDialog.getOpenFileNames(
            self._parent,
            strings_es.FileDialogs.PICK_PDFS_TITLE,
            "",
            strings_es.FileDialogs.PDF_FILTER,
        )
        return [Path(name) for name in selected]

    def pick_markdown_file(self) -> Path | None:
        selected, _ = QFileDialog.getOpenFileName(
            self._parent,
            strings_es.FileDialogs.PICK_MARKDOWN_TITLE,
            "",
            strings_es.FileDialogs.MARKDOWN_SOURCE_FILTER,
        )
        return Path(selected) if selected else None

    def markdown_to_pdf_options(self, source_name: str) -> MarkdownToPdfOptions | None:
        dialog = MarkdownToPdfDialog(source_name, self._parent)
        try:
            return dialog.options() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def pick_epub_file(self) -> Path | None:
        selected, _ = QFileDialog.getOpenFileName(
            self._parent,
            strings_es.FileDialogs.PICK_EPUB_TITLE,
            "",
            strings_es.FileDialogs.EPUB_SOURCE_FILTER,
        )
        return Path(selected) if selected else None

    def epub_to_pdf_options(self, source_name: str) -> EpubToPdfOptions | None:
        dialog = EpubToPdfDialog(source_name, self._parent)
        try:
            return dialog.options() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def epub_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int]
    ) -> EpubChoice | None:
        dialog = PdfToEpubDialog(
            total_pages,
            scanned_pages,
            engine=self._engine,
            source=source,
            initial_pages=self._initial_pages(),
            catalog=self._catalog,
            parent=self._parent,
        )
        try:
            return dialog.epub_choice() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def images_for_pdf(self, preselected: list[Path]) -> list[Path] | None:
        dialog = ImagesToPdfDialog(
            preselected, max_images=self._max_images, catalog=self._catalog, parent=self._parent
        )
        try:
            return dialog.images() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def range_preview(
        self,
        source: Path,
        groups: Sequence[Sequence[int]],
        mode: PreviewMode,
        total_pages: int | None = None,
    ) -> bool:
        """Confirmación visual de Cortar, Extraer o Eliminar. ``True`` si la persona continúa."""
        return self.range_preview_decision(source, groups, mode, total_pages).accepted

    def range_preview_decision(
        self,
        source: Path,
        groups: Sequence[Sequence[int]],
        mode: PreviewMode,
        total_pages: int | None = None,
    ) -> PreviewDecision:
        """Como ``range_preview``, y además devuelve los grupos en el orden que dejó la persona."""
        dialog = RangePreviewDialog(
            self._engine, source, groups, mode, parent=self._parent, total_pages=total_pages
        )
        try:
            accepted = bool(dialog.exec())
            return PreviewDecision(accepted, dialog.final_groups())
        finally:
            _dispose(dialog)

    def word_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int]
    ) -> WordChoice | None:
        dialog = WordOptionsDialog(
            total_pages,
            scanned_pages,
            engine=self._engine,
            source=source,
            initial_pages=self._initial_pages(),
            catalog=self._catalog,
            parent=self._parent,
        )
        try:
            return dialog.choice() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def markdown_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int]
    ) -> MarkdownChoice | None:
        dialog = MarkdownOptionsDialog(
            total_pages,
            scanned_pages,
            engine=self._engine,
            source=source,
            initial_pages=self._initial_pages(),
            catalog=self._catalog,
            parent=self._parent,
        )
        try:
            return dialog.choice() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def image_options(self, total_pages: int) -> tuple[ImageExportOptions, str | None] | None:
        dialog = ImageExportDialog(
            total_pages,
            max_side_px=self._max_side if self._max_side is not None else DEFAULT_MAX_IMAGE_SIDE_PX,
            engine=self._engine,
            source=self._current_source(),
            initial_pages=self._initial_pages(),
            catalog=self._catalog,
            parent=self._parent,
        )
        try:
            if not dialog.exec():
                return None
            return dialog.options(), dialog.range_text() or None
        finally:
            _dispose(dialog)

    def searchable_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int] = ()
    ) -> SearchableChoice | None:
        dialog = SearchableOptionsDialog(
            total_pages,
            scanned_pages,
            engine=self._engine,
            source=source,
            initial_pages=self._initial_pages(),
            catalog=self._catalog,
            parent=self._parent,
        )
        try:
            return dialog.choice() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def compress_options(
        self, source: Path, total_pages: int, size_bytes: int
    ) -> CompressChoice | None:
        use_case = self._estimate_compression
        estimator: ProgressCompressionEstimator | None = None
        if use_case is not None:

            def estimator(
                choice: CompressChoice, token: CancellationToken, progress: ProgressCallback
            ) -> CompressionEstimate:
                request = EstimateRequest(source, choice.level, choice.custom_strength)
                return use_case.execute(request, token, progress)

        find = self._find_target
        searcher: ProgressTargetSearcher | None = None
        if find is not None:

            def searcher(
                target: int,
                known: Mapping[int, CompressionEstimate],
                token: CancellationToken,
                progress: ProgressCallback,
            ) -> TargetSearchResult:
                return find.execute(TargetRequest(source, target, known), token, progress)

        dialog = CompressOptionsDialog(
            source.name,
            total_pages,
            size_bytes,
            self._parent,
            progress_estimator=estimator,
            progress_searcher=searcher,
        )
        try:
            return dialog.choice() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def protect_options(self, source: Path, total_pages: int) -> ProtectPdfOptions | None:
        dialog = ProtectPdfDialog(source.name, total_pages, self._parent, self._catalog)
        try:
            return dialog.options() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def page_number_options(self, source: Path, total_pages: int) -> PageNumberOptions | None:
        dialog = PageNumbersDialog(
            source.name,
            total_pages,
            self._parent,
            self._catalog,
        )
        try:
            return dialog.options() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def watermark_options(self, source: Path, total_pages: int) -> WatermarkOptions | None:
        dialog = WatermarkDialog(
            source.name,
            total_pages,
            self._parent,
            self._catalog,
        )
        try:
            return dialog.options() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def pick_protected_pdf(self) -> Path | None:
        selected, _ = QFileDialog.getOpenFileName(
            self._parent,
            strings_es.FileDialogs.PICK_PROTECTED_TITLE,
            "",
            strings_es.FileDialogs.PDF_FILTER,
        )
        return Path(selected) if selected else None

    def unlock_password(
        self, file_name: str, error: str, verify: PasswordVerifier | None = None
    ) -> Password | None:
        dialog = UnlockPdfDialog(file_name, self._parent, error, verify)
        try:
            return dialog.password() if dialog.exec() else None
        finally:
            _dispose(dialog)

    def _initial_pages(self) -> Sequence[int]:
        """Páginas elegidas en el panel de miniaturas al abrir el diálogo (base 0)."""
        return self._selected_pages() if self._selected_pages is not None else ()

    def _current_source(self) -> Path | None:
        return self._document_path() if self._document_path is not None else None

    def conflict(self, file_name: str, alternative: str) -> ConflictChoice:
        dialog = ConflictDialog(file_name, alternative, self._parent)
        dialog.exec()
        choice = dialog.choice
        _dispose(dialog)
        return choice

    def locked(self, message: str) -> LockedChoice:
        dialog = LockedDialog(message, self._parent)
        dialog.exec()
        choice = dialog.choice
        _dispose(dialog)
        return choice

    def ocr_fallback(self, operation: OperationKind, message: str) -> OcrFallback:
        dialog = OcrUnavailableDialog(operation, message, self._parent)
        dialog.exec()
        choice = dialog.choice
        _dispose(dialog)
        return choice

    def confirm_unprotected_copy(self, source_name: str) -> UnprotectedCopyDecision:
        """Avisa que el archivo nuevo no conservará la contraseña del PDF protegido abierto."""
        dialog = UnprotectedCopyDialog(source_name, self._parent)
        dialog.exec()
        decision = dialog.decision()
        _dispose(dialog)
        return decision

    def confirm(self, title: str, message: str) -> bool:
        box = QMessageBox(self._parent)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText(message)
        proceed = box.addButton(strings_es.WordDialog.CONTINUE, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(strings_es.Dialogs.CANCEL, QMessageBox.ButtonRole.RejectRole)
        box.exec()
        accepted = box.clickedButton() is proceed
        _dispose(box)
        return accepted

    def confirm_close(self, title: str, message: str) -> bool:
        """Aviso al cerrar con trabajo pendiente. ``True`` solo si se elige «Salir sin guardar»;
        «Seguir trabajando» es la opción por defecto y la de la tecla Esc."""
        text = strings_es.CloseWarning
        box = QMessageBox(self._parent)
        try:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(title)
            box.setText(message)
            leave = box.addButton(text.EXIT_ANYWAY, QMessageBox.ButtonRole.DestructiveRole)
            stay = box.addButton(text.KEEP_WORKING, QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(stay)
            box.setEscapeButton(stay)
            box.exec()
            return box.clickedButton() is leave
        finally:
            _dispose(box)

    def message(self, text: str) -> None:
        show_error(self._parent, text)

    def info(self, text: str) -> None:
        show_info(self._parent, text)

    def feedback(self, services: FeedbackServices) -> None:
        dialog = FeedbackDialog(
            services.send,
            services.copy,
            services.app_version,
            mail_configured=services.mail_configured,
            github_issues=services.github_issues,
            catalog=self._catalog,
            parent=self._parent,
        )
        dialog.exec()
        _dispose(dialog)
