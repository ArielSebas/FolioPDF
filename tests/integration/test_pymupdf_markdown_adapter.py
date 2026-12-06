"""Conversión real PDF a Markdown con PyMuPDF sobre un PDF sintético."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from application.cancellation import ThreadingCancellationToken
from application.ports.markdown_converter import markdown_progress_units
from domain.errors import (
    InputUnreadableError,
    NotAPdfError,
    OperationCancelledError,
    PasswordProtectedError,
    UnexpectedError,
)
from domain.markdown import MarkdownOptions
from domain.progress import ProgressUpdate
from domain.security import Password
from infrastructure.markdown.pymupdf_markdown_adapter import PyMuPdfMarkdownAdapter
from infrastructure.pdf.session_passwords import SessionPasswords
from tests.integration.conftest import EnvFactory

pytestmark = pytest.mark.integration


def build_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    first = doc.new_page(width=595, height=842)
    first.insert_text((60, 80), "Informe anual", fontsize=26, fontname="hebo")
    first.insert_text((60, 120), "Resumen ejecutivo", fontsize=17, fontname="hebo")
    first.insert_text((60, 150), "Este es un ", fontsize=11, fontname="helv")
    first.insert_text((122, 150), "texto importante", fontsize=11, fontname="hebo")
    first.insert_text((215, 150), " y ", fontsize=11, fontname="helv")
    first.insert_text((232, 150), "enfatizado", fontsize=11, fontname="heit")
    first.insert_text((290, 150), " del año.", fontsize=11, fontname="helv")
    # Las fuentes base de PDF no traen la viñeta: con Arial se prueba la viñeta real.
    arial = Path(r"C:\Windows\Fonts\arial.ttf")
    bullet = "•" if arial.is_file() else "-"
    for number, text in enumerate(("Primer punto", "Segundo punto", "Tercer punto")):
        first.insert_text(
            (72, 190 + number * 16),
            f"{bullet} {text}",
            fontsize=11,
            fontname="arial" if arial.is_file() else "helv",
            fontfile=str(arial) if arial.is_file() else None,
        )
    # Tabla 3x3 con bordes dibujados.
    left, top, cell_w, cell_h = 60.0, 300.0, 120.0, 24.0
    rows = [["Producto", "Cantidad", "Precio"], ["Lápiz", "10", "1|2"], ["Cuaderno", "5", "30"]]
    for r in range(3):
        for c in range(3):
            first.draw_rect(
                pymupdf.Rect(
                    left + c * cell_w, top + r * cell_h, left + (c + 1) * cell_w, top + (r + 1) * cell_h
                )
            )
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            first.insert_text(
                (left + c * cell_w + 6, top + r * cell_h + 16), value, fontsize=11, fontname="helv"
            )
    first.insert_text((60, 420), "Texto final de la primera página.", fontsize=11, fontname="helv")
    second = doc.new_page(width=595, height=842)
    second.insert_text((60, 80), "Segunda página", fontsize=20, fontname="hebo")
    second.insert_text((60, 120), "Contenido de la segunda página con ñandú y acentos.", fontsize=11)
    doc.new_page(width=595, height=842)  # tercera página en blanco
    doc.save(str(path))
    doc.close()
    return path


class Recorder:
    def __init__(self) -> None:
        self.updates: list[ProgressUpdate] = []

    def __call__(self, update: ProgressUpdate) -> None:
        self.updates.append(update)


def convert(
    source: Path,
    dest: Path,
    pages: list[int],
    options: MarkdownOptions | None = None,
    ocr_pages: frozenset[int] = frozenset(),
    adapter: PyMuPdfMarkdownAdapter | None = None,
) -> Recorder:
    recorder = Recorder()
    (adapter or PyMuPdfMarkdownAdapter()).convert(
        source,
        dest,
        pages,
        options or MarkdownOptions(),
        recorder,
        ThreadingCancellationToken(),
        ocr_pages,
    )
    return recorder


def test_headings_styles_lists_and_table(tmp_path: Path) -> None:
    source = build_pdf(tmp_path / "informe ñ.pdf")
    dest = tmp_path / "informe.md"
    convert(source, dest, [0, 1, 2])
    raw = dest.read_bytes()
    text = raw.decode("utf-8")  # UTF-8 válido
    assert b"\r\n" not in raw and text.endswith("\n") and not text.endswith("\n\n")
    assert "# Informe anual\n" in text
    assert "## Resumen ejecutivo\n" in text
    assert "**texto importante**" in text and "*enfatizado*" in text
    assert "- Primer punto\n- Segundo punto\n- Tercer punto" in text
    assert "| Producto | Cantidad | Precio |\n| --- | --- | --- |" in text
    assert r"| Lápiz | 10 | 1\|2 |" in text
    assert "| Cuaderno | 5 | 30 |" in text
    assert text.count("Producto") == 1 and text.count("Cuaderno") == 1  # sin duplicar la tabla
    assert "Texto final de la primera página." in text
    assert text.index("Texto final") > text.index("| Cuaderno |")  # orden vertical respetado
    assert "# Segunda página" in text and "ñandú y acentos" in text
    assert "\n---\n" not in text  # sin separadores de página por defecto


def test_page_breaks_are_optional(tmp_path: Path) -> None:
    source = build_pdf(tmp_path / "a.pdf")
    plain, with_breaks = tmp_path / "a.md", tmp_path / "b.md"
    convert(source, plain, [0, 1, 2])
    convert(source, with_breaks, [0, 1, 2], MarkdownOptions(include_page_breaks=True))
    assert "\n\n---\n\n" in with_breaks.read_text(encoding="utf-8")
    assert with_breaks.read_text(encoding="utf-8").count("\n\n---\n\n") == 1  # la 3.ª está vacía
    assert "\n\n---\n\n" not in plain.read_text(encoding="utf-8")


def test_a_page_range_converts_only_those_pages(tmp_path: Path) -> None:
    source = build_pdf(tmp_path / "a.pdf")
    dest = tmp_path / "a.md"
    convert(source, dest, [1])
    text = dest.read_text(encoding="utf-8")
    assert "Segunda página" in text and "Informe anual" not in text


def test_ocr_pages_never_get_invented_headings(tmp_path: Path) -> None:
    source = build_pdf(tmp_path / "a.pdf")
    dest = tmp_path / "a.md"
    convert(source, dest, [0, 1], ocr_pages=frozenset({0, 1}))
    text = dest.read_text(encoding="utf-8")
    assert "#" not in text
    assert "Informe anual" in text and "Segunda página" in text
    assert "| ---" not in text  # en OCR no se buscan tablas: el texto queda como párrafos


def test_progress_reports_pages_and_saving(tmp_path: Path) -> None:
    source = build_pdf(tmp_path / "a.pdf")
    recorder = convert(source, tmp_path / "a.md", [0, 1, 2])
    units = markdown_progress_units(3)
    assert {u.total_units for u in recorder.updates} == {units}
    done = [u.done_units for u in recorder.updates]
    assert done == sorted(done) and done[-1] == units
    assert 3 in done  # las tres páginas antes de guardar


def test_empty_document_text_writes_an_empty_file(tmp_path: Path) -> None:
    doc = pymupdf.open()
    doc.new_page()
    path = tmp_path / "blank.pdf"
    doc.save(str(path))
    doc.close()
    dest = tmp_path / "blank.md"
    convert(path, dest, [0])
    assert dest.read_text(encoding="utf-8") == ""


def test_cancellation_before_and_during_the_work_leaves_no_file(tmp_path: Path) -> None:
    source = build_pdf(tmp_path / "a.pdf")
    dest = tmp_path / "a.md"
    token = ThreadingCancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        PyMuPdfMarkdownAdapter().convert(
            source, dest, [0, 1], MarkdownOptions(), Recorder(), token
        )
    assert not dest.exists()

    class CancelOnSecondPage(Recorder):
        def __call__(self, update: ProgressUpdate) -> None:
            super().__call__(update)
            if update.done_units == 1:
                token2.cancel()

    token2 = ThreadingCancellationToken()
    with pytest.raises(OperationCancelledError):
        PyMuPdfMarkdownAdapter().convert(
            source, dest, [0, 1, 2], MarkdownOptions(), CancelOnSecondPage(), token2
        )
    assert not dest.exists()


def test_errors_are_controlled_and_never_leak_the_path(tmp_path: Path) -> None:
    adapter = PyMuPdfMarkdownAdapter()
    token = ThreadingCancellationToken()
    with pytest.raises(InputUnreadableError):
        adapter.convert(tmp_path / "no existe.pdf", tmp_path / "x.md", [0], MarkdownOptions(), Recorder(), token)
    broken = tmp_path / "roto.pdf"
    broken.write_bytes(b"esto no es un pdf")
    with pytest.raises(NotAPdfError):
        adapter.convert(broken, tmp_path / "x.md", [0], MarkdownOptions(), Recorder(), token)
    source = build_pdf(tmp_path / "a.pdf")
    with pytest.raises(UnexpectedError):
        adapter.convert(source, tmp_path / "x.md", [7], MarkdownOptions(), Recorder(), token)
    with pytest.raises(UnexpectedError):
        adapter.convert(source, tmp_path / "x.md", [], MarkdownOptions(), Recorder(), token)
    assert not (tmp_path / "x.md").exists()


def test_password_protected_pdf_uses_the_session_password(tmp_path: Path) -> None:
    source = build_pdf(tmp_path / "plano.pdf")
    protected = tmp_path / "protegido.pdf"
    with pymupdf.open(str(source)) as doc:
        doc.save(
            str(protected),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            user_pw="secreto",
            owner_pw="secreto",
        )
    store = SessionPasswords()
    adapter = PyMuPdfMarkdownAdapter(passwords=store)
    with pytest.raises(PasswordProtectedError):
        adapter.convert(
            protected, tmp_path / "x.md", [0], MarkdownOptions(), Recorder(), ThreadingCancellationToken()
        )
    store.remember(protected, Password("secreto"))
    dest = tmp_path / "x.md"
    convert(protected, dest, [0], adapter=adapter)
    assert "# Informe anual" in dest.read_text(encoding="utf-8")


def test_end_to_end_with_the_real_use_case_and_atomic_store(make_env: EnvFactory) -> None:
    from application.use_cases.convert_to_markdown import ConvertToMarkdown, MarkdownRequest

    env = make_env()
    source = build_pdf(env.work / "informe áéí.pdf")
    use_case = ConvertToMarkdown(
        env.validator, env.engine, env.ocr, PyMuPdfMarkdownAdapter(env.session_passwords), env.files, env.config
    )
    dest = env.work / "informe.md"
    result = use_case.execute(MarkdownRequest(source, dest), Recorder(), env.token())
    assert result.outputs == (dest,) and result.page_counts == (3,)
    assert "# Informe anual" in dest.read_text(encoding="utf-8")
    env.assert_clean()
