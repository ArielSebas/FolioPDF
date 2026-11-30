"""Composición de los casos de uso con los adaptadores reales, en ``tmp_path``.

No importa ``ui``: es el mismo cableado que hará ``folio_app.bootstrap``, reducido a lo que
necesitan las pruebas. Todas las rutas incluyen espacios, tildes y ``ñ``.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.use_cases.add_page_numbers import AddPageNumbersUseCase
from application.use_cases.add_watermark import AddWatermarkUseCase
from application.use_cases.compress_pdf import CompressPdfUseCase
from application.use_cases.estimate_compression import EstimatePdfCompressionUseCase, FindTargetStrengthUseCase
from application.use_cases.convert_to_word import ConvertToWord
from application.use_cases.delete_pages import DeletePages
from application.use_cases.extract_pages import ExtractPages
from application.use_cases.images_to_pdf import ImagesToPdf
from application.use_cases.make_searchable import MakeSearchablePdf
from application.use_cases.merge_pdfs import MergePdfs
from application.use_cases.pdf_to_images import PdfToImages
from application.use_cases.protect_pdf import ProtectPdfUseCase
from application.use_cases.rotate_pages import RotatePages
from application.use_cases.split_pdf import SplitPdf
from application.use_cases.unlock_pdf import UnlockPdfUseCase
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.progress import ProgressUpdate
from infrastructure.docx.pdf2docx_adapter import Pdf2DocxAdapter
from infrastructure.files.atomic_file_store import OWN_PREFIXES, AtomicFileStore
from infrastructure.images.pillow_adapter import PillowAdapter
from infrastructure.ocr.tesseract_adapter import TesseractOcrAdapter
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from infrastructure.pdf.session_passwords import SessionPasswords
from infrastructure.process.subprocess_runner import SubprocessRunner
from infrastructure.system.clock import SystemClock, SystemSleeper
from tests.support.tesseract_locator import locate_tesseract


class ProgressRecorder:
    def __init__(self) -> None:
        self.updates: list[ProgressUpdate] = []

    def __call__(self, update: ProgressUpdate) -> None:
        self.updates.append(update)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RealEnv:
    """Casos de uso con PyMuPDF, pdf2docx, Pillow, Tesseract y ``AtomicFileStore`` reales."""

    def __init__(self, root: Path, *, with_tesseract: bool = False, **config: object) -> None:
        self.work = root / "Mis documentos áéí ñandú"
        self.appdata = root / "Datos de FolioPDF ñ"
        self.work.mkdir(parents=True)
        tesseract: dict[str, str] = {}
        if with_tesseract:
            located = locate_tesseract()
            if isinstance(located, str):
                pytest.skip(located)
            tesseract = {"tesseract_path": str(located[0]), "tessdata_dir": str(located[1])}
        self.config = AppConfig(**{**tesseract, **config})  # type: ignore[arg-type]
        self.clock = SystemClock()
        self.sleeper = SystemSleeper()
        self.files = AtomicFileStore(
            self.config,
            self.clock,
            self.sleeper,
            journal_path=self.appdata / "temp_journal.json",
            tmp_dir=self.appdata / "tmp",
        )
        self.session_passwords = SessionPasswords()
        self.engine = PyMuPdfAdapter(passwords=self.session_passwords)
        self.ocr = TesseractOcrAdapter(
            self.config, SubprocessRunner(), self.clock, self.sleeper, self.files
        )
        self.docx = Pdf2DocxAdapter(passwords=self.session_passwords)
        self.images = PillowAdapter(self.engine)
        validator = ValidateInputFile(self.files, self.engine, self.config)
        self.validator = validator
        self.merge = MergePdfs(validator, self.engine, self.files, self.config)
        self.extract = ExtractPages(validator, self.engine, self.files, self.config)
        self.delete = DeletePages(validator, self.engine, self.files, self.config)
        self.split = SplitPdf(validator, self.engine, self.files, self.config)
        self.rotate = RotatePages(validator, self.engine, self.files, self.config)
        self.compress = CompressPdfUseCase(validator, self.engine, self.files, self.config)
        self.protect = ProtectPdfUseCase(validator, self.engine, self.files, self.config)
        self.unlock = UnlockPdfUseCase(validator, self.engine, self.files, self.config)
        self.add_page_numbers = AddPageNumbersUseCase(validator, self.engine, self.files, self.config)
        self.add_watermark = AddWatermarkUseCase(validator, self.engine, self.files, self.config)
        self.estimate = EstimatePdfCompressionUseCase(validator, self.engine, self.files)
        self.find_target = FindTargetStrengthUseCase(validator, self.files, self.estimate)
        self.word = ConvertToWord(
            validator, self.engine, self.ocr, self.docx, self.files, self.config
        )
        self.searchable = MakeSearchablePdf(
            validator, self.engine, self.ocr, self.files, self.config
        )
        self.to_images = PdfToImages(
            validator, self.engine, self.images, self.files, self.config
        )
        self.from_images = ImagesToPdf(self.images, self.files, self.config)

    @staticmethod
    def token() -> ThreadingCancellationToken:
        return ThreadingCancellationToken()

    def own_temps(self) -> list[Path]:
        """Temporales de FolioPDF en la carpeta de trabajo (recursivo) y en el ``tmp`` propio."""
        found = [p for p in self.work.rglob("*") if p.name.startswith(OWN_PREFIXES)]
        tmp = self.appdata / "tmp"
        if tmp.exists():
            found.extend(p for p in tmp.iterdir() if p.name.startswith(OWN_PREFIXES))
        return found

    def journal(self) -> list[str]:
        path = self.appdata / "temp_journal.json"
        if not path.exists():
            return []
        entries: list[str] = json.loads(path.read_text(encoding="utf-8"))
        return entries

    def assert_clean(self) -> None:
        assert self.own_temps() == []
        assert self.journal() == []

    def listing(self) -> dict[str, str]:
        """Nombre relativo -> hash de cada archivo de la carpeta de trabajo."""
        return {
            str(p.relative_to(self.work)): sha256(p) for p in self.work.rglob("*") if p.is_file()
        }


EnvFactory = Callable[..., RealEnv]


@pytest.fixture
def make_env(tmp_path: Path) -> EnvFactory:
    created: list[int] = []

    def factory(**options: object) -> RealEnv:
        created.append(1)
        return RealEnv(tmp_path / f"entorno {len(created)}", **options)  # type: ignore[arg-type]

    return factory


@pytest.fixture
def env(make_env: EnvFactory) -> RealEnv:
    return make_env()
