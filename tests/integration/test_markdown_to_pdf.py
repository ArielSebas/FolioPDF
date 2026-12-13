"""Markdown a PDF con PyMuPDF, markdown-it-py y ``AtomicFileStore`` reales, sin red."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from application.use_cases.markdown_to_pdf import (
    MarkdownToPdf,
    MarkdownToPdfOutcome,
    MarkdownToPdfRequest,
)
from domain.errors import FileEmptyError, NotATextFileError, OperationCancelledError
from domain.markdown_to_pdf import MarkdownMargins, MarkdownPageSize, MarkdownToPdfOptions
from infrastructure.markdown.pymupdf_md_to_pdf_adapter import PyMuPdfMarkdownToPdfAdapter
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256

pytestmark = pytest.mark.integration

# Sin ligaduras ("fi" -> "ﬁ") para poder buscar texto normal en lo extraído.
_NO_LIGATURES = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES

GFM = """# Título principal ñandú

Párrafo con **negrita**, *cursiva* y ~~tachado~~. Acentos: áéíóú ü, ¿Cómo estás?

## Listas

- Primer elemento
- Segundo elemento
  - Anidado

1. Uno
2. Dos

> Una cita importante

| Nombre | Edad |
|--------|------|
| Ana    | 30   |
| Íñigo  | 41   |

```python
def saludar():
    return "hola"
```
"""


def make_use_case(env: RealEnv) -> MarkdownToPdf:
    return MarkdownToPdf(PyMuPdfMarkdownToPdfAdapter(env.config), env.files, env.config)


def convert(
    env: RealEnv,
    text: str | bytes,
    options: MarkdownToPdfOptions = MarkdownToPdfOptions(),
    name: str = "notas ñ.md",
) -> tuple[Path, MarkdownToPdfOutcome]:
    source = env.work / name
    source.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    destination = source.with_suffix(".pdf")
    outcome = make_use_case(env).execute(
        MarkdownToPdfRequest(source, destination, options), ProgressRecorder(), env.token()
    )
    return destination, outcome


def read_text(pdf: Path) -> str:
    with pymupdf.open(str(pdf)) as doc:
        return "\n".join(page.get_text(flags=_NO_LIGATURES) for page in doc)


def image_count(pdf: Path) -> int:
    with pymupdf.open(str(pdf)) as doc:
        return sum(len(page.get_images()) for page in doc)


def test_gfm_document_becomes_a_valid_pdf_with_extractable_text(env: RealEnv) -> None:
    pdf, outcome = convert(env, GFM)
    source = env.work / "notas ñ.md"
    before = sha256(source)
    assert make_use_case(env).execute(
        MarkdownToPdfRequest(source, env.work / "otra copia.pdf", overwrite=True),
        ProgressRecorder(),
        env.token(),
    )
    assert outcome.result.outputs == (pdf,)
    assert outcome.skipped_images == 0
    text = read_text(pdf)
    for expected in (
        "Título principal ñandú",
        "negrita",
        "cursiva",
        "tachado",
        "áéíóú ü, ¿Cómo estás?",
        "Primer elemento",
        "Anidado",
        "Una cita importante",
        "Nombre",
        "Íñigo",
        "def saludar():",
    ):
        assert expected in text
    assert "**" not in text and "~~" not in text and "|---" not in text
    with pymupdf.open(str(pdf)) as doc:
        assert doc.page_count == outcome.result.page_counts[0] >= 1
    assert sha256(source) == before
    env.assert_clean()


def test_long_document_paginates(env: RealEnv) -> None:
    body = "\n\n".join(f"Párrafo {n}: " + "texto de relleno " * 30 for n in range(80))
    pdf, outcome = convert(env, body)
    with pymupdf.open(str(pdf)) as doc:
        assert doc.page_count == outcome.result.page_counts[0] > 1


def test_utf8_with_bom_is_accepted(env: RealEnv) -> None:
    pdf, _ = convert(env, b"\xef\xbb\xbf# Con BOM \xc3\xb1")
    assert "Con BOM ñ" in read_text(pdf)


@pytest.mark.parametrize(
    ("size", "expected"),
    [(MarkdownPageSize.A4, (595, 842)), (MarkdownPageSize.LETTER, (612, 792))],
)
def test_page_size_is_applied(
    env: RealEnv, size: MarkdownPageSize, expected: tuple[int, int]
) -> None:
    pdf, _ = convert(env, "# Hola", MarkdownToPdfOptions(size, MarkdownMargins.NARROW))
    with pymupdf.open(str(pdf)) as doc:
        assert (round(doc[0].rect.width), round(doc[0].rect.height)) == expected


def test_margins_are_applied(env: RealEnv) -> None:
    def left_edge(margins: MarkdownMargins) -> float:
        pdf, _ = convert(env, "Texto", MarkdownToPdfOptions(margins=margins), f"m {margins}.md")
        with pymupdf.open(str(pdf)) as doc:
            return float(doc[0].get_text("blocks")[0][0])

    narrow, wide = left_edge(MarkdownMargins.NARROW), left_edge(MarkdownMargins.WIDE)
    assert wide - narrow == pytest.approx(36, abs=2)


# --- Seguridad sin red --------------------------------------------------------------------------


def test_raw_html_is_shown_as_literal_text_and_never_loaded(env: RealEnv) -> None:
    md = (
        "Antes\n\n<script>alert(1)</script>\n\n"
        '<img src="https://ejemplo.com/x.png">\n\n<style>body{display:none}</style>\n\n'
        'En línea <iframe src="https://ejemplo.com"></iframe> fin'
    )
    pdf, outcome = convert(env, md)
    text = read_text(pdf)
    assert "<script>alert(1)</script>" in text
    assert '<img src="https://ejemplo.com/x.png">' in text
    assert "<style>body{display:none}</style>" in text
    assert "<iframe" in text and "fin" in text
    assert image_count(pdf) == 0
    assert outcome.skipped_images == 0


def test_remote_image_is_replaced_and_counted_without_breaking_the_conversion(
    env: RealEnv,
) -> None:
    md = (
        "Texto previo\n\n![Logo](https://ejemplo.com/logo.png)\n\n"
        "![Otra](//ejemplo.com/a.png) ![Dato](data:image/png;base64,iVBORw0KGgo=) "
        "![Local](file:///C:/secreto.png)\n\nTexto final"
    )
    pdf, outcome = convert(env, md)
    text = read_text(pdf)
    assert "[Imagen omitida: Logo]" in text
    assert "Texto previo" in text and "Texto final" in text
    assert "ejemplo.com" not in text
    # ``file:`` no es un enlace válido para markdown-it: queda como texto literal y no se carga.
    assert "![Local](file:///C:/secreto.png)" in text
    assert outcome.skipped_images == 3
    assert image_count(pdf) == 0


def test_path_traversal_is_blocked(env: RealEnv) -> None:
    outside = env.work.parent / "fuera.png"
    Image.new("RGB", (40, 40), (255, 0, 0)).save(outside)
    pdf, outcome = convert(env, "![Secreto](../fuera.png)\n\n![Otro](sub/../../fuera.png)")
    text = read_text(pdf)
    assert "[Imagen omitida: Secreto]" in text
    assert "fuera.png" not in text and ".." not in text
    assert outcome.skipped_images == 2
    assert image_count(pdf) == 0


def test_absolute_and_unc_image_paths_are_blocked(env: RealEnv) -> None:
    outside = env.work.parent / "abs.png"
    Image.new("RGB", (40, 40), (255, 0, 0)).save(outside)
    pdf, outcome = convert(env, f"![A](<{outside.as_posix()}>) ![B](<\\\\\\\\servidor\\\\x.png>)")
    assert outcome.skipped_images == 2
    assert image_count(pdf) == 0
    assert str(env.work.parent) not in read_text(pdf)


def test_symlink_escaping_the_folder_is_blocked(env: RealEnv) -> None:
    outside = env.work.parent / "secreto.png"
    Image.new("RGB", (40, 40), (255, 0, 0)).save(outside)
    link = env.work / "enlace.png"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("no se pueden crear enlaces simbólicos en este equipo")
    pdf, outcome = convert(env, "![Enlace](enlace.png)")
    assert outcome.skipped_images == 1
    assert image_count(pdf) == 0


def test_invalid_images_are_skipped(env: RealEnv) -> None:
    (env.work / "falsa.png").write_bytes(b"no soy una imagen")
    (env.work / "gif.gif").write_bytes(b"GIF89a")
    Image.new("RGB", (10, 10)).save(env.work / "bmp.bmp")
    (env.work / "carpeta.png").mkdir()
    md = "![a](falsa.png) ![b](gif.gif) ![c](bmp.bmp) ![d](carpeta.png) ![e](no-existe.png)"
    pdf, outcome = convert(env, md)
    assert outcome.skipped_images == 5
    assert image_count(pdf) == 0


@pytest.mark.parametrize(
    ("file_name", "pillow_format"), [("foto.png", "PNG"), ("foto.jpg", "JPEG"), ("foto.webp", "WEBP")]
)
def test_valid_local_image_is_embedded(env: RealEnv, file_name: str, pillow_format: str) -> None:
    Image.new("RGB", (300, 200), (10, 120, 200)).save(env.work / file_name, pillow_format)
    pdf, outcome = convert(env, f"Antes\n\n![Foto]({file_name})\n\nDespués")
    assert outcome.skipped_images == 0
    assert image_count(pdf) == 1
    assert "Imagen omitida" not in read_text(pdf)


def test_local_image_in_subfolder_with_spaces_and_huge_image_fits_the_page(env: RealEnv) -> None:
    folder = env.work / "mis fotos"
    folder.mkdir()
    Image.new("RGB", (3000, 6000), (10, 120, 200)).save(folder / "grande ñ.png")
    pdf, outcome = convert(env, "![Grande](mis%20fotos/grande%20%C3%B1.png)")
    assert outcome.skipped_images == 0
    with pymupdf.open(str(pdf)) as doc:
        assert doc.page_count == 1
        rect = doc[0].get_image_rects(doc[0].get_images()[0][0])[0]
        assert rect.width <= 595 - 108 + 1 and rect.height <= 842 - 108 + 1


def test_image_over_the_configured_limit_is_skipped(make_env: object) -> None:
    pytest.importorskip("PIL")
    env = make_env(max_image_side_px=100)  # type: ignore[operator]
    Image.new("RGB", (200, 50)).save(env.work / "ancha.png")
    _pdf, outcome = convert(env, "![Ancha](ancha.png)")
    assert outcome.skipped_images == 1


# --- Errores y garantías --------------------------------------------------------------------------


def test_empty_markdown_fails_with_file_empty_error(env: RealEnv) -> None:
    source = env.work / "vacío.md"
    source.write_bytes(b"")
    with pytest.raises(FileEmptyError):
        make_use_case(env).execute(
            MarkdownToPdfRequest(source, env.work / "vacío.pdf"), ProgressRecorder(), env.token()
        )
    assert not (env.work / "vacío.pdf").exists()
    env.assert_clean()


@pytest.mark.parametrize("data", [b"\x89PNG\r\n\x1a\n\x00\x00", "ñ".encode("latin-1") * 3])
def test_binary_or_non_utf8_fails_without_leftovers(env: RealEnv, data: bytes) -> None:
    with pytest.raises(NotATextFileError):
        convert(env, data)
    assert not (env.work / "notas ñ.pdf").exists()
    env.assert_clean()


def test_cancelled_conversion_leaves_nothing_behind(env: RealEnv) -> None:
    source = env.work / "largo.md"
    source.write_text("\n\n".join("Párrafo " * 60 for _ in range(200)), encoding="utf-8")
    before = sha256(source)
    token = env.token()

    def cancel_on_first_page(update: object) -> None:
        token.cancel()

    with pytest.raises(OperationCancelledError):
        make_use_case(env).execute(
            MarkdownToPdfRequest(source, env.work / "largo.pdf"), cancel_on_first_page, token
        )
    assert not (env.work / "largo.pdf").exists()
    assert sha256(source) == before
    env.assert_clean()


def test_progress_is_monotonic_and_reaches_100(env: RealEnv) -> None:
    source = env.work / "p.md"
    source.write_text(GFM * 20, encoding="utf-8")
    recorder = ProgressRecorder()
    make_use_case(env).execute(
        MarkdownToPdfRequest(source, env.work / "p.pdf"), recorder, env.token()
    )
    percents = [u.percent for u in recorder.updates]
    assert percents == sorted(percents)
    assert percents[-1] == 100