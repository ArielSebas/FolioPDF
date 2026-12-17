"""Composición de la aplicación: crea los adaptadores reales y los inyecta en los casos de uso.

Es el único módulo fuera de ``infrastructure`` que importa ``infrastructure``. El resto de la
aplicación (``__main__`` y, más adelante, ``ui``) recibe un ``AppContainer`` cuyos campos
están tipados con los puertos de ``application``, nunca con clases concretas.

Rutas:
- Configuración: ``%APPDATA%\\FolioPDF\\config.json`` (o ``--config``), sobre los valores por
  defecto empaquetados en ``<app>/config/folio.defaults.json`` si existe.
- Datos locales: ``%LOCALAPPDATA%\\FolioPDF`` (``tmp``, ``temp_journal.json``,
  ``recent_files.json`` y ``logs``).
- Tesseract: una ruta relativa se resuelve contra la carpeta de la aplicación; si no hay ruta
  configurada se usa ``<app>/third_party/tesseract/tesseract.exe`` cuando existe.
"""
from __future__ import annotations

import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from application.ports.docx_converter import DocxConverterPort
from application.ports.feedback import FeedbackPort
from application.ports.file_store import CleanupReport, FileStorePort
from application.ports.image_converter import ImageConverterPort
from application.ports.epub_converter import EpubConverterPort
from application.ports.epub_to_pdf_converter import EpubToPdfConverterPort
from application.ports.markdown_converter import MarkdownConverterPort
from application.ports.markdown_to_pdf_converter import MarkdownToPdfConverter
from application.ports.ocr_engine import OcrEnginePort
from application.ports.page_cache import PageCachePort
from application.ports.pdf_engine import PdfEnginePort
from application.ports.process import SubprocessRunnerPort
from application.ports.system import ClockPort, InstanceLockPort, SleeperPort, UrlOpenerPort
from application.ports.theme import AppearanceStorePort, SystemThemePort
from application.use_cases.analyze_scanned_pages import AnalyzeScannedPages
from application.use_cases.cleanup_orphans import CleanupOrphans
from application.use_cases.add_page_numbers import AddPageNumbersUseCase
from application.use_cases.add_watermark import AddWatermarkUseCase
from application.use_cases.compress_pdf import CompressPdfUseCase
from application.use_cases.estimate_compression import (
    EstimatePdfCompressionUseCase,
    FindTargetStrengthUseCase,
)
from application.use_cases.convert_to_epub import ConvertToEpub
from application.use_cases.convert_to_markdown import ConvertToMarkdown
from application.use_cases.convert_to_word import ConvertToWord
from application.use_cases.delete_pages import DeletePages
from application.use_cases.epub_to_pdf import EpubToPdf
from application.use_cases.extract_pages import ExtractPages
from application.use_cases.find_moved_file import FindMovedFile
from application.use_cases.images_to_pdf import ImagesToPdf
from application.use_cases.insert_pages import InsertPages
from application.use_cases.make_searchable import MakeSearchablePdf
from application.use_cases.markdown_to_pdf import MarkdownToPdf
from application.use_cases.merge_pdfs import MergePdfs
from application.use_cases.pdf_to_images import PdfToImages
from application.use_cases.protect_pdf import ProtectPdfUseCase
from application.use_cases.recent_files import RecentFiles
from application.use_cases.rotate_pages import RotatePages
from application.use_cases.send_feedback import SendFeedback
from application.use_cases.split_pdf import SplitPdf
from application.use_cases.unlock_pdf import UnlockPdfUseCase
from application.use_cases.validate_input import OpenDocument, ValidateInputFile
from domain.config import AppConfig
from domain.feedback import is_valid_email
from folio_app import __version__
from infrastructure.cache.lru_page_cache import LruPageCache
from infrastructure.config.config_loader import (
    ConfigIssue,
    default_config_path,
    default_data_dir,
    load_config,
)
from infrastructure.config.config_writer import JsonAppearanceStore
from infrastructure.docx.pdf2docx_adapter import Pdf2DocxAdapter
from infrastructure.feedback.github_issues_adapter import GithubIssuesFeedbackAdapter
from infrastructure.feedback.mailto_adapter import MailtoFeedbackAdapter
from infrastructure.files.atomic_file_store import AtomicFileStore
from infrastructure.files.bounded_pdf_search import BoundedPdfSearch
from infrastructure.files.json_recent_files import RECENT_FILE_NAME, JsonRecentFilesStore
from infrastructure.epub.pymupdf_epub_adapter import PyMuPdfEpubAdapter
from infrastructure.epub.pymupdf_epub_to_pdf_adapter import PyMuPdfEpubToPdfAdapter
from infrastructure.markdown.pymupdf_markdown_adapter import PyMuPdfMarkdownAdapter
from infrastructure.markdown.pymupdf_md_to_pdf_adapter import PyMuPdfMarkdownToPdfAdapter
from infrastructure.images.pillow_adapter import PillowAdapter
from infrastructure.logging_setup import configure_logging
from infrastructure.ocr.tesseract_adapter import TesseractOcrAdapter
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from infrastructure.pdf.session_passwords import SessionPasswords
from infrastructure.process.subprocess_runner import SubprocessRunner
from infrastructure.system.clock import SystemClock, SystemSleeper
from infrastructure.system.instance_lock import FileInstanceLock
from infrastructure.system.url_opener import WindowsUrlOpener
from infrastructure.system.user_folders import WindowsUserFolders
from infrastructure.system.windows_theme import WindowsSystemThemeAdapter

DEFAULTS_FILE = Path("config") / "folio.defaults.json"
BUNDLED_TESSERACT = Path("third_party") / "tesseract" / "tesseract.exe"
JOURNAL_FILE = "temp_journal.json"


@dataclass(frozen=True)
class AppContainer:
    """Todo lo que necesita la interfaz, ya cableado."""

    config: AppConfig
    config_path: Path
    config_issues: tuple[ConfigIssue, ...]
    loaded_config_files: tuple[Path, ...]
    app_dir: Path
    data_dir: Path
    log_path: Path | None
    app_version: str

    # Puertos obligatorios
    pdf_engine: PdfEnginePort
    ocr_engine: OcrEnginePort
    docx_converter: DocxConverterPort
    markdown_converter: MarkdownConverterPort
    markdown_to_pdf_converter: MarkdownToPdfConverter
    epub_converter: EpubConverterPort
    epub_to_pdf_converter: EpubToPdfConverterPort
    image_converter: ImageConverterPort
    feedback: FeedbackPort

    # Puertos auxiliares
    page_cache: PageCachePort
    files: FileStorePort
    clock: ClockPort
    sleeper: SleeperPort
    subprocess_runner: SubprocessRunnerPort
    url_opener: UrlOpenerPort
    instance_lock: InstanceLockPort
    system_theme: SystemThemePort
    appearance_store: AppearanceStorePort

    # Casos de uso
    validate_input: ValidateInputFile
    open_document: OpenDocument
    merge: MergePdfs
    extract: ExtractPages
    delete: DeletePages
    split: SplitPdf
    rotate: RotatePages
    compress: CompressPdfUseCase
    protect: ProtectPdfUseCase
    unlock: UnlockPdfUseCase
    add_page_numbers: AddPageNumbersUseCase
    add_watermark: AddWatermarkUseCase
    estimate_compression: EstimatePdfCompressionUseCase
    find_target_strength: FindTargetStrengthUseCase
    convert_to_word: ConvertToWord
    convert_to_markdown: ConvertToMarkdown
    markdown_to_pdf: MarkdownToPdf
    convert_to_epub: ConvertToEpub
    epub_to_pdf: EpubToPdf
    analyze_scanned_pages: AnalyzeScannedPages
    make_searchable: MakeSearchablePdf
    pdf_to_images: PdfToImages
    images_to_pdf: ImagesToPdf
    insert_pages: InsertPages
    send_feedback: SendFeedback
    cleanup_orphans: CleanupOrphans
    recent_files: RecentFiles
    find_moved_file: FindMovedFile


def application_dir() -> Path:
    """Carpeta de recursos de la aplicación (``third_party``, ``config``, ``ui/styles``).

    - PyInstaller (``--onedir``): ``sys._MEIPASS`` (la subcarpeta ``_internal``).
    - Nuitka (``--standalone``): la carpeta del ejecutable.
    - Desarrollo: la raíz del repositorio.
    """
    bundle = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and isinstance(bundle, str):
        return Path(bundle).resolve()
    if getattr(sys, "frozen", False) or "__compiled__" in globals():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resolve_tesseract_paths(config: AppConfig, app_dir: Path) -> AppConfig:
    """Resuelve rutas relativas de Tesseract contra ``app_dir`` y usa el binario empaquetado
    cuando no hay ninguno configurado."""
    tesseract = config.tesseract_path.strip()
    if tesseract:
        exe = Path(tesseract)
        if not exe.is_absolute():
            exe = app_dir / exe
    else:
        bundled = app_dir / BUNDLED_TESSERACT
        exe = bundled if bundled.is_file() else Path()
    tessdata = config.tessdata_dir.strip()
    tessdata_path = Path(tessdata) if tessdata else None
    if tessdata_path is not None and not tessdata_path.is_absolute():
        tessdata_path = app_dir / tessdata_path
    return config.model_copy(
        update={
            "tesseract_path": str(exe) if exe != Path() else "",
            "tessdata_dir": str(tessdata_path) if tessdata_path is not None else "",
        }
    )


def build_container(
    config_path: Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    app_dir: Path | None = None,
    data_dir: Path | None = None,
    setup_logging: bool = True,
) -> AppContainer:
    """Carga la configuración, prepara el registro local y cablea adaptadores y casos de uso."""
    base = app_dir if app_dir is not None else application_dir()
    data = data_dir if data_dir is not None else default_data_dir(environ)
    log_path = configure_logging(data / "logs") if setup_logging else None
    user_config = config_path if config_path is not None else default_config_path(environ)
    defaults = base / DEFAULTS_FILE
    loaded = load_config(user_config, defaults_path=defaults if defaults.is_file() else None)
    config = resolve_tesseract_paths(loaded.config, base)

    clock = SystemClock()
    sleeper = SystemSleeper()
    runner = SubprocessRunner()
    url_opener = WindowsUrlOpener()
    instance_lock = FileInstanceLock(data)
    files = AtomicFileStore(
        config, clock, sleeper, journal_path=data / JOURNAL_FILE, tmp_dir=data / "tmp"
    )
    # Contraseñas de los PDF abiertos: solo en memoria, compartidas por el motor y Word.
    session_passwords = SessionPasswords()
    engine = PyMuPdfAdapter(
        max_render_pixels=config.max_render_pixels, passwords=session_passwords
    )
    ocr = TesseractOcrAdapter(config, runner, clock, sleeper, files)
    docx = Pdf2DocxAdapter(passwords=session_passwords)
    markdown = PyMuPdfMarkdownAdapter(passwords=session_passwords)
    markdown_to_pdf = PyMuPdfMarkdownToPdfAdapter(config)
    epub = PyMuPdfEpubAdapter(markdown, passwords=session_passwords)
    epub_to_pdf = PyMuPdfEpubToPdfAdapter(config)
    images = PillowAdapter(engine, config.max_image_pixels)
    # Con un correo válido en config.json se usa `mailto:`; si no, la página de GitHub Issues.
    feedback: FeedbackPort = (
        MailtoFeedbackAdapter(config, url_opener)
        if is_valid_email(config.developer_email)
        else GithubIssuesFeedbackAdapter(url_opener)
    )

    validator = ValidateInputFile(files, engine, config)
    estimate_compression = EstimatePdfCompressionUseCase(validator, engine, files)
    return AppContainer(
        config=config,
        config_path=user_config,
        config_issues=loaded.issues,
        loaded_config_files=loaded.loaded_files,
        app_dir=base,
        data_dir=data,
        log_path=log_path,
        app_version=__version__,
        pdf_engine=engine,
        ocr_engine=ocr,
        docx_converter=docx,
        markdown_converter=markdown,
        markdown_to_pdf_converter=markdown_to_pdf,
        epub_converter=epub,
        epub_to_pdf_converter=epub_to_pdf,
        image_converter=images,
        feedback=feedback,
        page_cache=LruPageCache(config.page_cache_size),
        files=files,
        clock=clock,
        sleeper=sleeper,
        subprocess_runner=runner,
        url_opener=url_opener,
        instance_lock=instance_lock,
        system_theme=WindowsSystemThemeAdapter(),
        appearance_store=JsonAppearanceStore(user_config),
        validate_input=validator,
        open_document=OpenDocument(validator, engine),
        merge=MergePdfs(validator, engine, files, config),
        extract=ExtractPages(validator, engine, files, config),
        delete=DeletePages(validator, engine, files, config),
        split=SplitPdf(validator, engine, files, config),
        rotate=RotatePages(validator, engine, files, config),
        compress=CompressPdfUseCase(validator, engine, files, config),
        protect=ProtectPdfUseCase(validator, engine, files, config),
        unlock=UnlockPdfUseCase(validator, engine, files, config),
        add_page_numbers=AddPageNumbersUseCase(validator, engine, files, config),
        add_watermark=AddWatermarkUseCase(validator, engine, files, config),
        estimate_compression=estimate_compression,
        find_target_strength=FindTargetStrengthUseCase(validator, files, estimate_compression),
        convert_to_word=ConvertToWord(validator, engine, ocr, docx, files, config),
        convert_to_markdown=ConvertToMarkdown(validator, engine, ocr, markdown, files, config),
        markdown_to_pdf=MarkdownToPdf(markdown_to_pdf, files, config),
        convert_to_epub=ConvertToEpub(validator, engine, ocr, epub, files, config),
        epub_to_pdf=EpubToPdf(epub_to_pdf, files, config),
        analyze_scanned_pages=AnalyzeScannedPages(validator, engine, config),
        make_searchable=MakeSearchablePdf(validator, engine, ocr, files, config),
        pdf_to_images=PdfToImages(validator, engine, images, files, config),
        images_to_pdf=ImagesToPdf(images, files, config),
        insert_pages=InsertPages(validator, engine, images, files, config),
        send_feedback=SendFeedback(feedback),
        cleanup_orphans=CleanupOrphans(files, clock, config, instance_lock),
        recent_files=RecentFiles(JsonRecentFilesStore(data / RECENT_FILE_NAME, files), files),
        find_moved_file=FindMovedFile(BoundedPdfSearch(clock), WindowsUserFolders(), files),
    )


class OrphanCleanup:
    """Limpieza de huérfanos en un hilo en segundo plano, sin bloquear el arranque."""

    def __init__(self, use_case: CleanupOrphans) -> None:
        self._use_case = use_case
        self.report: CleanupReport | None = None
        self._thread = threading.Thread(target=self._run, name="foliopdf-cleanup", daemon=True)

    def start(self) -> OrphanCleanup:
        self._thread.start()
        return self

    def _run(self) -> None:
        self.report = self._use_case.execute()  # nunca lanza

    def wait(self, timeout_s: float) -> CleanupReport | None:
        self._thread.join(timeout_s)
        return self.report


def start_orphan_cleanup(container: AppContainer) -> OrphanCleanup:
    return OrphanCleanup(container.cleanup_orphans).start()
