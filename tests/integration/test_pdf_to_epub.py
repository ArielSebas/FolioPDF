"""PDF a EPUB con PyMuPDF, markdown-it-py y ``AtomicFileStore`` reales, sin red."""
from __future__ import annotations

import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pymupdf
import pytest

from application.cancellation import CancellationToken
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult, ResultNotice
from application.use_cases.convert_to_epub import ConvertToEpub, EpubRequest
from application.use_cases.epub_to_pdf import EpubToPdf, EpubToPdfRequest
from domain.epub_to_pdf import EpubToPdfOptions, is_safe_epub_entry_name
from domain.errors import OperationCancelledError, PasswordProtectedError
from domain.markdown import MarkdownOptions
from domain.ocr_selection import OcrMode
from domain.pdf_to_epub import PdfToEpubOptions
from infrastructure.epub.pymupdf_epub_adapter import PyMuPdfEpubAdapter
from infrastructure.epub.pymupdf_epub_to_pdf_adapter import PyMuPdfEpubToPdfAdapter
from infrastructure.markdown.pymupdf_markdown_adapter import PyMuPdfMarkdownAdapter
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support import pdf_factory as factory

pytestmark = pytest.mark.integration

XHTML = "{http://www.w3.org/1999/xhtml}"
OPF = "{http://www.idpf.org/2007/opf}"
DC = "{http://purl.org/dc/elements/1.1/}"
_NO_LIGATURES = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES

EXPECTED_ENTRIES = {
    "mimetype",
    "META-INF/container.xml",
    "OEBPS/content.opf",
    "OEBPS/nav.xhtml",
    "OEBPS/style.css",
}
ALLOWED_TAGS = {
    "html", "head", "meta", "title", "link", "body", "h1", "h2", "h3", "h4", "h5", "h6", "p",
    "ul", "ol", "li", "a", "strong", "em", "code", "pre", "blockquote", "hr", "br", "table",
    "thead", "tbody", "tr", "th", "td", "nav",
}  # fmt: skip

BODY_LINES = (
    "Párrafo con acentos: áéíóú ñ ¿Cómo estás? ¡Qué bien!",
    "El ñandú corre por la pampa mientras la canción suena fuerte.",
    "Otra línea de texto normal para fijar el tamaño del cuerpo.",
    "Más texto de relleno en español: acción, lección y niño.",
    "Cierre del párrafo con paréntesis (así) y comillas «latinas».",
)


def build_book_pdf(path: Path, *, title: str = "", author: str = "") -> Path:
    doc = pymupdf.open()
    first = doc.new_page(width=595, height=842)
    first.insert_text((60, 80), "Primer capítulo", fontsize=24, fontname="hebo")
    first.insert_text((60, 118), "Sección uno", fontsize=16, fontname="hebo")
    for number, line in enumerate(BODY_LINES):
        first.insert_text((60, 150 + number * 16), line, fontsize=11, fontname="helv")
    left, top, cell_w, cell_h = 60.0, 300.0, 120.0, 24.0
    rows = [["Producto", "Cantidad", "Precio"], ["Lápiz", "10", "2"], ["Cuaderno", "5", "30"]]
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
    first.insert_text((60, 420), "Texto final del primer capítulo.", fontsize=11, fontname="helv")
    second = doc.new_page(width=595, height=842)
    second.insert_text((60, 80), "Segundo capítulo", fontsize=24, fontname="hebo")
    for number, line in enumerate(BODY_LINES):
        second.insert_text((60, 120 + number * 16), line, fontsize=11, fontname="helv")
    if title or author:
        doc.set_metadata({"title": title, "author": author})
    doc.save(str(path))
    doc.close()
    return path


def build_hostile_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 80), "Prueba de seguridad", fontsize=24, fontname="hebo")
    lines = (
        "<script>alert(1)</script>",
        '<img src="http://ejemplo.com/x.png">',
        "<style>body { display: none }</style> <iframe src=\"http://ejemplo.com\"></iframe>",
        "![Logo](https://ejemplo.com/logo.png) y [clic](javascript:alert(1))",
        "[archivo](file:///C:/Windows/notepad.exe) [relativo](otro.html) [web](https://ejemplo.com)",
        "Texto normal & con <b>etiquetas</b> y \"comillas\".",
    )
    for number, line in enumerate(lines):
        page.insert_text((60, 130 + number * 18), line, fontsize=11, fontname="helv")
    doc.save(str(path))
    doc.close()
    return path


def make_use_case(env: RealEnv) -> ConvertToEpub:
    markdown = PyMuPdfMarkdownAdapter(passwords=env.session_passwords)
    converter = PyMuPdfEpubAdapter(markdown, passwords=env.session_passwords)
    return ConvertToEpub(env.validator, env.engine, env.ocr, converter, env.files, env.config)


def convert(
    env: RealEnv, source: Path, name: str = "libro ñ.epub", **kwargs: object
) -> tuple[Path, OperationResult]:
    destination = env.work / name
    result = make_use_case(env).execute(
        EpubRequest(source, destination, **kwargs),  # type: ignore[arg-type]
        ProgressRecorder(),
        env.token(),
    )
    return destination, result


def parse_all(epub: Path) -> dict[str, ET.Element]:
    """Cada documento XML del EPUB, ya analizado (falla si alguno no está bien formado)."""
    parsed: dict[str, ET.Element] = {}
    with zipfile.ZipFile(epub) as archive:
        for name in archive.namelist():
            if name.endswith((".xml", ".opf", ".xhtml")):
                parsed[name] = ET.fromstring(archive.read(name))
    return parsed


def chapter_names(epub: Path) -> list[str]:
    with zipfile.ZipFile(epub) as archive:
        return sorted(n for n in archive.namelist() if n.startswith("OEBPS/ch"))


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def body_text(root: ET.Element) -> str:
    return " ".join("".join(root.itertext()).split())


# --- Conversión real ---------------------------------------------------------------------------


def test_real_pdf_becomes_a_valid_epub3_with_chapters_table_and_spanish_text(env: RealEnv) -> None:
    source = build_book_pdf(env.work / "informe ñ.pdf", title="Informe anual", author="Ana Peña")
    before = sha256(source)
    epub, result = convert(env, source)
    assert result.outputs == (epub,) and result.page_counts == (2,) and result.notices == ()
    assert sha256(source) == before  # el PDF original no cambia
    env.assert_clean()

    documents = parse_all(epub)  # todos bien formados
    assert set(documents) == {
        "META-INF/container.xml",
        "OEBPS/content.opf",
        "OEBPS/nav.xhtml",
        "OEBPS/ch001.xhtml",
        "OEBPS/ch002.xhtml",
    }
    opf = documents["OEBPS/content.opf"]
    assert opf.get("version") == "3.0"
    assert opf.findtext(f"{OPF}metadata/{DC}title") == "Informe anual"
    assert opf.findtext(f"{OPF}metadata/{DC}creator") == "Ana Peña"
    assert opf.findtext(f"{OPF}metadata/{DC}language") == "es"
    assert (opf.findtext(f"{OPF}metadata/{DC}identifier") or "").startswith("urn:uuid:")
    manifest = {i.get("id"): i for i in opf.findall(f"{OPF}manifest/{OPF}item")}
    assert manifest["nav"].get("properties") == "nav"
    assert [i.get("idref") for i in opf.findall(f"{OPF}spine/{OPF}itemref")] == ["ch001", "ch002"]

    nav = documents["OEBPS/nav.xhtml"]
    links = nav.findall(f".//{XHTML}nav//{XHTML}a")
    assert [(a.get("href"), a.text) for a in links] == [
        ("ch001.xhtml", "Primer capítulo"),
        ("ch002.xhtml", "Segundo capítulo"),
    ]

    first = documents["OEBPS/ch001.xhtml"]
    assert first.findtext(f"{XHTML}head/{XHTML}title") == "Primer capítulo"
    assert first.findtext(f".//{XHTML}h1") == "Primer capítulo"
    assert first.findtext(f".//{XHTML}h2") == "Sección uno"
    text = body_text(first)
    assert "áéíóú ñ ¿Cómo estás? ¡Qué bien!" in text and "Texto final del primer capítulo." in text
    table = first.find(f".//{XHTML}table")
    assert table is not None
    assert [th.text for th in table.findall(f".//{XHTML}th")] == ["Producto", "Cantidad", "Precio"]
    assert "Lápiz" in body_text(table) and len(table.findall(f".//{XHTML}tr")) == 3
    assert "ñandú" in body_text(documents["OEBPS/ch002.xhtml"])


def test_zip_layout_follows_the_epub_standard(env: RealEnv) -> None:
    epub, _ = convert(env, build_book_pdf(env.work / "a.pdf"))
    with zipfile.ZipFile(epub) as archive:
        assert archive.testzip() is None
        infos = archive.infolist()
        assert infos[0].filename == "mimetype"  # primera entrada
        assert infos[0].compress_type == zipfile.ZIP_STORED  # sin comprimir
        assert archive.read("mimetype") == b"application/epub+zip"  # sin salto de línea
        assert not infos[0].extra  # el estándar prohíbe campos extra en la cabecera
        names = [info.filename for info in infos]
        assert len(names) == len(set(names))
        assert set(names) == EXPECTED_ENTRIES | {"OEBPS/ch001.xhtml", "OEBPS/ch002.xhtml"}
        assert all(is_safe_epub_entry_name(name) for name in names)
        assert all(info.compress_type == zipfile.ZIP_DEFLATED for info in infos[1:])
        css = archive.read("OEBPS/style.css").decode("utf-8")
        assert "pre-wrap" in css
    assert zipfile.is_zipfile(epub) and epub.read_bytes()[:2] == b"PK"


def test_title_author_language_and_chapter_options(env: RealEnv) -> None:
    source = build_book_pdf(env.work / "a.pdf", title="Del PDF", author="Autor del PDF")
    options = PdfToEpubOptions(title="Título <&> propio", author="Otra Persona", language="en_us")
    epub, _ = convert(env, source, options=options)
    opf = parse_all(epub)["OEBPS/content.opf"]
    assert opf.findtext(f"{OPF}metadata/{DC}title") == "Título <&> propio"
    assert opf.findtext(f"{OPF}metadata/{DC}creator") == "Otra Persona"
    assert opf.findtext(f"{OPF}metadata/{DC}language") == "en-US"
    assert parse_all(epub)["OEBPS/ch001.xhtml"].get("lang") == "en-US"


def test_title_falls_back_to_the_pdf_metadata_then_to_the_original_name(env: RealEnv) -> None:
    with_meta, _ = convert(env, build_book_pdf(env.work / "x.pdf", title="Metadato"), "m.epub")
    opf = parse_all(with_meta)["OEBPS/content.opf"]
    assert opf.findtext(f"{OPF}metadata/{DC}title") == "Metadato"
    plain, _ = convert(env, build_book_pdf(env.work / "mi libro ñ.pdf"), "p.epub")
    opf = parse_all(plain)["OEBPS/content.opf"]
    assert opf.findtext(f"{OPF}metadata/{DC}title") == "mi libro ñ"
    assert opf.find(f"{OPF}metadata/{DC}creator") is None  # sin autor no se inventa uno


def test_without_splitting_there_is_a_single_chapter(env: RealEnv) -> None:
    source = build_book_pdf(env.work / "a.pdf")
    epub, _ = convert(env, source, options=PdfToEpubOptions(split_chapters=False))
    assert chapter_names(epub) == ["OEBPS/ch001.xhtml"]
    text = body_text(parse_all(epub)["OEBPS/ch001.xhtml"])
    assert "Primer capítulo" in text and "Segundo capítulo" in text


def test_page_range_limits_the_book(env: RealEnv) -> None:
    source = build_book_pdf(env.work / "a.pdf")
    epub, result = convert(env, source, range_text="2")
    assert result.page_counts == (1,)
    text = body_text(parse_all(epub)["OEBPS/ch001.xhtml"])
    assert "Segundo capítulo" in text and "Primer capítulo" not in text


def test_pdf_without_text_gives_a_valid_book_and_the_scanned_notice(env: RealEnv) -> None:
    source = factory.make_scanned_pdf(env.work / "escaneado.pdf", pages=2)
    epub, result = convert(env, source, mode=OcrMode.DISABLED)
    assert result.notices == (ResultNotice.SCANNED_PAGES_WITHOUT_TEXT,)
    parse_all(epub)  # sigue siendo un EPUB bien formado
    assert chapter_names(epub) == ["OEBPS/ch001.xhtml"]
    env.assert_clean()


def test_encrypted_pdf_is_rejected_without_leftovers(env: RealEnv) -> None:
    source = factory.make_encrypted_pdf(env.work / "cifrado.pdf")
    with pytest.raises(PasswordProtectedError):
        convert(env, source)
    assert not (env.work / "libro ñ.epub").exists()
    env.assert_clean()


# --- Seguridad --------------------------------------------------------------------------------------


def test_raw_html_and_remote_resources_from_the_pdf_never_become_markup(env: RealEnv) -> None:
    epub, _ = convert(env, build_hostile_pdf(env.work / "hostil.pdf"))
    documents = parse_all(epub)  # el XML sigue bien formado
    chapters = [root for name, root in documents.items() if name.startswith("OEBPS/ch")]
    assert chapters
    text = " ".join(body_text(root) for root in chapters)
    assert "<script>alert(1)</script>" in text  # literal, como texto
    assert '<img src="http://ejemplo.com/x.png">' in text
    assert "<style>body { display: none }</style>" in text
    assert "Logo" in text  # la imagen Markdown queda como su texto alternativo
    for name, root in documents.items():
        for element in root.iter():
            tag = local(element.tag)
            if name.endswith(".opf") or name.endswith("container.xml"):
                continue
            assert tag in ALLOWED_TAGS, (name, tag)
            assert "src" not in element.attrib, (name, tag)
            assert "style" not in element.attrib or tag in {"th", "td"}, (name, tag)
            assert not any(key.lower().startswith("on") for key in element.attrib), (name, tag)
    hrefs = {
        element.get("href", "")
        for name, root in documents.items()
        if name.startswith("OEBPS/ch")
        for element in root.iter()
        if element.get("href") is not None
    }
    assert hrefs - {"style.css"} == {"https://ejemplo.com"}  # solo el enlace web permitido
    with zipfile.ZipFile(epub) as archive:
        raw = b"".join(archive.read(n) for n in archive.namelist() if n.startswith("OEBPS/ch"))
    for forbidden in (b"<script", b"<img", b"<iframe", b"<style", b'href="javascript', b'href="file', b'href="otro'):
        assert forbidden not in raw.lower()


# --- Ida y vuelta -------------------------------------------------------------------------------------


def test_round_trip_pdf_to_epub_to_pdf_keeps_toc_and_spanish_text(env: RealEnv) -> None:
    source = build_book_pdf(env.work / "informe.pdf", title="Informe anual", author="Ana Peña")
    epub, _ = convert(env, source)
    back = env.work / "de vuelta.pdf"
    outcome = EpubToPdf(PyMuPdfEpubToPdfAdapter(env.config), env.files, env.config).execute(
        EpubToPdfRequest(epub, back, EpubToPdfOptions()), ProgressRecorder(), env.token()
    )
    assert outcome.result.outputs == (back,) and outcome.toc_entries == 2
    with pymupdf.open(str(back)) as pdf:
        toc = pdf.get_toc()
        assert [entry[1] for entry in toc] == ["Primer capítulo", "Segundo capítulo"]
        assert all(1 <= entry[2] <= pdf.page_count for entry in toc) and toc[1][2] >= toc[0][2]
        assert pdf.metadata is not None
        assert pdf.metadata["title"] == "Informe anual" and pdf.metadata["author"] == "Ana Peña"
        text = "\n".join(page.get_text(flags=_NO_LIGATURES) for page in pdf)
        assert "áéíóú ñ ¿Cómo estás? ¡Qué bien!" in text
        assert "Texto final del primer capítulo." in text
        assert "Lápiz" in text and "Cuaderno" in text
        assert sum(len(page.get_images()) for page in pdf) == 0
    env.assert_clean()


def test_round_trip_of_the_hostile_pdf_loads_nothing_remote(env: RealEnv) -> None:
    epub, _ = convert(env, build_hostile_pdf(env.work / "hostil.pdf"))
    back = env.work / "hostil de vuelta.pdf"
    EpubToPdf(PyMuPdfEpubToPdfAdapter(env.config), env.files, env.config).execute(
        EpubToPdfRequest(epub, back), ProgressRecorder(), env.token()
    )
    with pymupdf.open(str(back)) as pdf:
        assert sum(len(page.get_images()) for page in pdf) == 0
        assert "<script>alert(1)</script>" in pdf[0].get_text(flags=_NO_LIGATURES)
        kinds = {link["kind"] for page in pdf for link in page.get_links()}
        assert kinds <= {pymupdf.LINK_URI, pymupdf.LINK_GOTO}


# --- Cancelación y progreso ------------------------------------------------------------------------


def test_cancelled_conversion_leaves_nothing_behind(env: RealEnv) -> None:
    source = build_book_pdf(env.work / "largo.pdf")
    before = sha256(source)
    temp_root = Path(tempfile.gettempdir())
    leftovers = {p.name for p in temp_root.glob("foliopdf-epub-*")}
    token = env.token()

    def cancel_on_first_update(update: object) -> None:
        token.cancel()

    with pytest.raises(OperationCancelledError):
        make_use_case(env).execute(
            EpubRequest(source, env.work / "largo.epub"), cancel_on_first_update, token
        )
    assert not (env.work / "largo.epub").exists()
    assert sha256(source) == before
    assert {p.name for p in temp_root.glob("foliopdf-epub-*")} == leftovers  # sin carpetas temporales
    env.assert_clean()


class _CancellingMarkdown:
    """Escribe el Markdown y cancela justo después: el adaptador no debe empaquetar nada."""

    def __init__(self, token: CancellationToken) -> None:
        self.token = token
        self.calls = 0

    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: object,
        options: MarkdownOptions,
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        self.calls += 1
        dest.write_text("# Uno\n\ntexto\n", encoding="utf-8")
        self.token.cancel()  # type: ignore[attr-defined]


def test_adapter_checks_cancellation_after_the_markdown_and_writes_no_epub(env: RealEnv) -> None:
    source = build_book_pdf(env.work / "a.pdf")
    token = env.token()
    markdown = _CancellingMarkdown(token)
    adapter = PyMuPdfEpubAdapter(markdown)  # type: ignore[arg-type]
    dest = env.work / "cancelado.epub"
    with pytest.raises(OperationCancelledError):
        adapter.convert(source, dest, [0, 1], PdfToEpubOptions(), ProgressRecorder(), token)
    assert markdown.calls == 1 and not dest.exists()


def test_the_temporary_markdown_folder_is_removed_after_success(env: RealEnv) -> None:
    temp_root = Path(tempfile.gettempdir())
    leftovers = {p.name for p in temp_root.glob("foliopdf-epub-*")}
    convert(env, build_book_pdf(env.work / "a.pdf"))
    assert {p.name for p in temp_root.glob("foliopdf-epub-*")} == leftovers


def test_progress_is_monotonic_and_reaches_100_only_at_the_end(env: RealEnv) -> None:
    source = build_book_pdf(env.work / "a.pdf")
    recorder = ProgressRecorder()
    make_use_case(env).execute(
        EpubRequest(source, env.work / "p.epub"), recorder, env.token()
    )
    percents = [update.percent for update in recorder.updates]
    assert percents == sorted(percents) and percents[-1] == 100
    assert all(p < 100 for p in percents[:-1])
    stages = {update.stage for update in recorder.updates}
    assert "Creando el libro EPUB" in stages and "Guardando el archivo Markdown" not in stages
