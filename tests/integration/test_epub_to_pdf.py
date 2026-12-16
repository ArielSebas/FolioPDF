"""EPUB a PDF con PyMuPDF y ``AtomicFileStore`` reales, sin red."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pymupdf
import pytest

from application.messages_es import MessageCatalog
from application.use_cases.epub_to_pdf import EpubToPdf, EpubToPdfOutcome, EpubToPdfRequest
from domain.epub_to_pdf import (
    LIMIT_KIND_EPUB_CONTENT,
    MAX_EPUB_ENTRIES,
    EpubFontSize,
    EpubPageSize,
    EpubToPdfOptions,
)
from domain.errors import (
    EpubDrmProtectedError,
    InvalidEpubError,
    LimitExceededError,
    OperationCancelledError,
)
from domain.file_policy import LIMIT_KIND_PAGES
from infrastructure.epub import pymupdf_epub_to_pdf_adapter as adapter_module
from infrastructure.epub.pymupdf_epub_to_pdf_adapter import PyMuPdfEpubToPdfAdapter
from tests.integration.conftest import EnvFactory, ProgressRecorder, RealEnv, sha256
from tests.support.epub_factory import (
    CONTAINER_XML,
    DRM_ENCRYPTION_XML,
    build_epub,
    chapter_body,
    font_obfuscation_xml,
)

pytestmark = pytest.mark.integration

_NO_LIGATURES = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES


@pytest.fixture
def mupdf_forbidden(monkeypatch: pytest.MonkeyPatch) -> None:
    """Falla si el archivo llega a MuPDF: el rechazo debe ocurrir en la revisión previa del ZIP."""

    def forbidden(*_args: object) -> object:
        raise AssertionError("el EPUB no debía llegar a MuPDF")

    monkeypatch.setattr(adapter_module, "_open_epub", forbidden)


def make_use_case(env: RealEnv) -> EpubToPdf:
    return EpubToPdf(PyMuPdfEpubToPdfAdapter(env.config), env.files, env.config)


def convert(
    env: RealEnv,
    data: bytes,
    options: EpubToPdfOptions = EpubToPdfOptions(),
    name: str = "novela ñ.epub",
) -> tuple[Path, EpubToPdfOutcome]:
    source = env.work / name
    source.write_bytes(data)
    destination = source.with_suffix(".pdf")
    outcome = make_use_case(env).execute(
        EpubToPdfRequest(source, destination, options), ProgressRecorder(), env.token()
    )
    return destination, outcome


def text_of(pdf: Path) -> str:
    with pymupdf.open(str(pdf)) as doc:
        return "\n".join(page.get_text(flags=_NO_LIGATURES) for page in doc)


def assert_rejected_without_leftovers(env: RealEnv, data: bytes, error: type[Exception]) -> Exception:
    source = env.work / "libro.epub"
    source.write_bytes(data)
    destination = env.work / "libro.pdf"
    with pytest.raises(error) as raised:
        make_use_case(env).execute(
            EpubToPdfRequest(source, destination), ProgressRecorder(), env.token()
        )
    assert not destination.exists()
    env.assert_clean()
    return raised.value


# --- Conversión real -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "expected"), [(EpubPageSize.A4, (595, 842)), (EpubPageSize.LETTER, (612, 792))]
)
def test_valid_epub_becomes_a_pdf_with_spanish_text(
    env: RealEnv, size: EpubPageSize, expected: tuple[int, int]
) -> None:
    data = build_epub()
    source = env.work / "novela ñ.epub"
    pdf, outcome = convert(env, data, EpubToPdfOptions(page_size=size))
    assert sha256(source) == __import__("hashlib").sha256(data).hexdigest()  # original intacto
    assert outcome.result.outputs == (pdf,)
    text = text_of(pdf)
    assert "¿Párrafo 0 del capítulo 1? ¡Acción, canción y niño! áéíóú ñ" in text
    assert "Capítulo 3" in text
    with pymupdf.open(str(pdf)) as doc:
        assert doc.page_count == outcome.result.page_counts[0] > 1
        assert {(round(p.rect.width), round(p.rect.height)) for p in doc} == {expected}
    env.assert_clean()


def test_font_size_changes_the_number_of_pages(env: RealEnv) -> None:
    data = build_epub(chapters=2, paragraphs=40)
    counts = {
        font: convert(env, data, EpubToPdfOptions(font_size=font), f"libro {font}.epub")[1]
        .result.page_counts[0]
        for font in EpubFontSize
    }
    assert counts[EpubFontSize.SMALL] < counts[EpubFontSize.NORMAL] < counts[EpubFontSize.LARGE]


def test_toc_and_metadata_are_kept(env: RealEnv) -> None:
    pdf, outcome = convert(env, build_epub(chapters=3))
    with pymupdf.open(str(pdf)) as doc:
        toc = doc.get_toc()
        assert [entry[1] for entry in toc] == ["Capítulo 1", "Capítulo 2", "Capítulo 3"]
        assert [entry[0] for entry in toc] == [1, 1, 1]
        assert all(1 <= entry[2] <= doc.page_count for entry in toc)
        assert [entry[2] for entry in toc] == sorted(entry[2] for entry in toc)
        assert doc.metadata is not None
        assert doc.metadata["title"] == "Libro de prueba ñandú"
        assert doc.metadata["author"] == "Autora Peñalosa"
    assert outcome.toc_entries == 3


def test_internal_links_point_to_the_right_page_and_local_links_are_removed(env: RealEnv) -> None:
    last = 2
    links = (
        f'<p><a href="c{last}.xhtml#inicio">Ir al último</a> '
        '<a href="https://ejemplo.com/a">web</a> '
        '<a href="file:///C:/Windows/notepad.exe">archivo</a> '
        '<a href="javascript:alert(1)">js</a></p>'
    )
    bodies = [links + chapter_body(i, 20) for i in range(3)]
    pdf, _ = convert(env, build_epub(bodies=bodies))
    with pymupdf.open(str(pdf)) as doc:
        last_start = next(entry[2] for entry in doc.get_toc() if entry[1] == "Capítulo 3") - 1
        found = [link for page in doc for link in page.get_links()]
        internal = [link for link in found if link["kind"] == pymupdf.LINK_GOTO]
        assert internal and all(link["page"] == last_start for link in internal)
        assert {link.get("uri") for link in found if link["kind"] == pymupdf.LINK_URI} == {
            "https://ejemplo.com/a"
        }
        assert {link["kind"] for link in found} <= {pymupdf.LINK_GOTO, pymupdf.LINK_URI}


def test_scripts_and_remote_images_do_not_break_or_load(env: RealEnv) -> None:
    body = (
        "<p>Antes del guion</p><script>document.write('inyectado')</script>"
        '<p><img src="http://ejemplo.com/x.png" alt="remota"/></p>'
        '<p><img src="https://ejemplo.com/y.png"/></p><p>Después del guion</p>'
    )
    pdf, _ = convert(env, build_epub(bodies=[body]))
    text = text_of(pdf)
    assert "Antes del guion" in text and "Después del guion" in text
    assert "inyectado" not in text
    with pymupdf.open(str(pdf)) as doc:
        assert sum(len(page.get_images()) for page in doc) == 0


def test_local_files_outside_the_epub_are_never_read(env: RealEnv) -> None:
    from PIL import Image

    secret = env.work / "secreto.png"
    Image.new("RGB", (60, 60), (255, 0, 0)).save(secret)
    body = (
        f'<p><img src="{secret.as_uri()}"/><img src="{secret}"/>'
        '<img src="../../secreto.png"/></p><p>Fin</p>'
    )
    pdf, _ = convert(env, build_epub(bodies=[body]))
    with pymupdf.open(str(pdf)) as doc:
        assert sum(len(page.get_images()) for page in doc) == 0


def test_font_obfuscation_is_accepted(env: RealEnv) -> None:
    data = build_epub(
        extra_files={
            "META-INF/encryption.xml": font_obfuscation_xml(),
            "OEBPS/fuente.otf": b"\x00\x01fuente ofuscada",
        }
    )
    pdf, outcome = convert(env, data)
    assert outcome.result.page_counts[0] >= 1
    assert "Capítulo 1" in text_of(pdf)


def test_page_limit_is_enforced(make_env: EnvFactory) -> None:
    env = make_env(max_pages=2)
    error = assert_rejected_without_leftovers(env, build_epub(chapters=3), LimitExceededError)
    assert isinstance(error, LimitExceededError) and error.kind == LIMIT_KIND_PAGES


def test_cancelled_conversion_leaves_nothing_behind(env: RealEnv) -> None:
    source = env.work / "largo.epub"
    data = build_epub(chapters=4, paragraphs=40)
    source.write_bytes(data)
    token = env.token()

    def cancel_on_first_update(update: object) -> None:
        token.cancel()

    with pytest.raises(OperationCancelledError):
        make_use_case(env).execute(
            EpubToPdfRequest(source, env.work / "largo.pdf"), cancel_on_first_update, token
        )
    assert not (env.work / "largo.pdf").exists()
    assert source.read_bytes() == data
    env.assert_clean()


def test_progress_is_monotonic_and_reaches_100(env: RealEnv) -> None:
    source = env.work / "p.epub"
    source.write_bytes(build_epub(chapters=3))
    recorder = ProgressRecorder()
    make_use_case(env).execute(EpubToPdfRequest(source, env.work / "p.pdf"), recorder, env.token())
    percents = [update.percent for update in recorder.updates]
    assert percents == sorted(percents) and percents[-1] == 100


# --- Rechazos ---------------------------------------------------------------------------------------


@pytest.mark.usefixtures("mupdf_forbidden")
def test_not_a_zip_is_invalid(env: RealEnv) -> None:
    assert_rejected_without_leftovers(env, b"esto no es un zip, es texto", InvalidEpubError)


@pytest.mark.usefixtures("mupdf_forbidden")
def test_zip_without_container_is_invalid(env: RealEnv) -> None:
    assert_rejected_without_leftovers(env, build_epub(include_container=False), InvalidEpubError)


@pytest.mark.usefixtures("mupdf_forbidden")
def test_wrong_mimetype_is_invalid(env: RealEnv) -> None:
    assert_rejected_without_leftovers(env, build_epub(mimetype="application/zip"), InvalidEpubError)


def test_zip_with_only_container_is_invalid(env: RealEnv) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("META-INF/container.xml", CONTAINER_XML)
    assert_rejected_without_leftovers(env, buffer.getvalue(), InvalidEpubError)


@pytest.mark.usefixtures("mupdf_forbidden")
def test_real_drm_is_rejected(env: RealEnv) -> None:
    data = build_epub(extra_files={"META-INF/encryption.xml": DRM_ENCRYPTION_XML})
    assert_rejected_without_leftovers(env, data, EpubDrmProtectedError)


@pytest.mark.usefixtures("mupdf_forbidden")
def test_drm_is_found_even_with_odd_case(env: RealEnv) -> None:
    data = build_epub(extra_files={"meta-inf/Encryption.XML": DRM_ENCRYPTION_XML})
    assert_rejected_without_leftovers(env, data, EpubDrmProtectedError)


@pytest.mark.usefixtures("mupdf_forbidden")
@pytest.mark.parametrize("entry", ["../fuera.txt", "OEBPS/../../fuera.txt", "/abs.txt", "C:/win.ini"])
def test_path_traversal_entry_is_rejected(env: RealEnv, entry: str) -> None:
    assert_rejected_without_leftovers(env, build_epub(extra_files={entry: "x"}), InvalidEpubError)


@pytest.mark.usefixtures("mupdf_forbidden")
def test_too_many_entries_is_rejected(env: RealEnv) -> None:
    extra = {f"OEBPS/relleno/{n}.txt": "x" for n in range(MAX_EPUB_ENTRIES)}
    error = assert_rejected_without_leftovers(env, build_epub(extra_files=extra), LimitExceededError)
    assert isinstance(error, LimitExceededError) and error.kind == LIMIT_KIND_EPUB_CONTENT


@pytest.mark.usefixtures("mupdf_forbidden")
def test_zip_bomb_is_rejected_before_mupdf(env: RealEnv) -> None:
    buffer = io.BytesIO(build_epub())
    with zipfile.ZipFile(buffer, "a", zipfile.ZIP_DEFLATED) as archive:
        with archive.open("OEBPS/bomba.bin", "w", force_zip64=True) as entry:
            zeros = b"\x00" * (8 * 1024 * 1024)
            for _ in range(19):  # 152 MB descomprimidos, unos 150 KB comprimidos
                entry.write(zeros)
    data = buffer.getvalue()
    assert len(data) < 1024 * 1024
    error = assert_rejected_without_leftovers(env, data, LimitExceededError)
    assert isinstance(error, LimitExceededError) and error.kind == LIMIT_KIND_EPUB_CONTENT


@pytest.mark.usefixtures("mupdf_forbidden")
def test_forged_header_sizes_are_caught(env: RealEnv) -> None:
    """Una cabecera que declara menos bytes de los reales no pasa la comprobación del CRC."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", CONTAINER_XML)
        archive.writestr("OEBPS/grande.xhtml", b"A" * 100_000)
    raw = bytearray(buffer.getvalue())
    # Rebaja el tamaño descomprimido declarado de la última entrada en ambas cabeceras.
    for signature, offset in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        position = raw.rfind(signature)
        raw[position + offset : position + offset + 4] = (10).to_bytes(4, "little")
    assert_rejected_without_leftovers(env, bytes(raw), InvalidEpubError)


def test_messages_for_epub_errors_are_spanish_and_actionable() -> None:
    catalog = MessageCatalog()
    invalid = catalog.message_for(InvalidEpubError("novela.epub"))
    drm = catalog.message_for(EpubDrmProtectedError("novela.epub"))
    content = catalog.message_for(LimitExceededError("novela.epub", LIMIT_KIND_EPUB_CONTENT, 2000))
    assert "«novela.epub»" in invalid and "EPUB válido" in invalid and "elige otro archivo" in invalid
    assert "«novela.epub»" in drm and "DRM" in drm and "sin DRM" in drm
    assert "demasiados archivos o datos" in content
