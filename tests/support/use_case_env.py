"""Entorno de pruebas con todos los casos de uso conectados a fakes en memoria."""
from __future__ import annotations

from pathlib import Path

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
from domain.scan_policy import PageClass
from tests.support.fakes import (
    CallLog,
    FakeClock,
    FakeDocxConverter,
    FakeImageConverter,
    FakeOcrEngine,
    FakePage,
    FakePdfEngine,
    InMemoryFileStore,
)


def noop_progress(update: ProgressUpdate) -> None:
    return None


class UseCaseEnv:
    """Un único almacén y motor en memoria compartidos por todos los casos de uso."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        self.engine = FakePdfEngine(self.files, self.log)
        self.ocr = FakeOcrEngine(self.log)
        self.docx = FakeDocxConverter(self.files, self.log)
        self.images = FakeImageConverter(self.files, self.log)
        self.clock = FakeClock()
        self.config = config if config is not None else AppConfig()
        self.token = ThreadingCancellationToken()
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

    def add_pdf(
        self, path: Path, pages: int, page_class: PageClass = PageClass.TEXT
    ) -> None:
        stem = path.stem
        self.engine.add_document(
            path,
            [FakePage(f"{stem}#{i + 1}", page_class=page_class) for i in range(pages)],
        )

    def add_image(self, path: Path) -> None:
        self.files.put(path, b"IMG:" + path.name.encode("utf-8"))

    def began_write(self) -> bool:
        return any(entry.startswith("store.begin_write") for entry in self.log.entries)

    def snapshot(self) -> tuple[dict[Path, bytes], set[Path]]:
        return dict(self.files.files), set(self.files.dirs)

    def assert_nothing_left(self, before: tuple[dict[Path, bytes], set[Path]]) -> None:
        """Ni salidas, ni carpetas, ni temporales, ni journal: todo igual que antes."""
        assert self.files.files == before[0]
        assert self.files.dirs == before[1]
        assert self.files.leftover_temps() == []
        assert self.files.journal == []