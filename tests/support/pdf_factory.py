"""Genera PDFs sintéticos pequeños (máximo 10 páginas y 1 MB) para las pruebas de integración."""
from __future__ import annotations

import io
import os
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

MAX_PAGES = 10
MAX_BYTES = 1_000_000
PAGE_W = 595.0
PAGE_H = 842.0
DEFAULT_PASSWORD = "secreto"


def page_marker(page_number: int) -> str:
    """Texto único por página (base 1) para comprobar contenido y orden."""
    return f"PAGINA-{page_number:02d}"


def _check(pages: int) -> None:
    if not 1 <= pages <= MAX_PAGES:
        raise ValueError(f"pages debe estar entre 1 y {MAX_PAGES}")


def _save(doc: pymupdf.Document, path: Path, **options: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path), **options)
    doc.close()
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("el PDF de prueba supera 1 MB")
    return path


def make_text_pdf(path: Path, pages: int = 3, prefix: str = "") -> Path:
    """Páginas con texto real: ``PAGINA-01``... más líneas de relleno (``prefix`` opcional)."""
    _check(pages)
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_text((72, 100), f"{prefix}{page_marker(number)}", fontsize=18)
        for line in range(10):
            page.insert_text((72, 140 + line * 16), f"Línea {line} de prueba con acentos ñ á é.", fontsize=11)
    return _save(doc, path)


def scan_image_bytes(label: str = "ESCANEADO", size: tuple[int, int] = (600, 800)) -> bytes:
    """JPEG pequeño con texto dibujado: simula una página escaneada (sin capa de texto)."""
    image = Image.new("L", size, color=255)
    draw = ImageDraw.Draw(image)
    draw.text((40, 60), label, fill=0)
    draw.rectangle((30, 30, size[0] - 30, size[1] - 30), outline=0, width=3)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=60)
    return buffer.getvalue()


def make_scanned_pdf(path: Path, pages: int = 2) -> Path:
    """Páginas con solo una imagen a página completa y sin texto."""
    _check(pages)
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_image(page.rect, stream=scan_image_bytes(f"ESCANEADO {number}"))
    return _save(doc, path)


def make_empty_pdf(path: Path, pages: int = 2) -> Path:
    """Páginas en blanco: sin texto ni imágenes."""
    _check(pages)
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=PAGE_W, height=PAGE_H)
    return _save(doc, path)


def make_rotated_pdf(path: Path, rotations: tuple[int, ...] = (0, 90, 180, 270)) -> Path:
    """Una página con texto por cada rotación indicada."""
    _check(len(rotations))
    doc = pymupdf.open()
    for number, rotation in enumerate(rotations, start=1):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_text((72, 100), page_marker(number), fontsize=18)
        page.set_rotation(rotation)
    return _save(doc, path)


def make_mixed_size_pdf(path: Path) -> Path:
    """Tres páginas de tamaños distintos: A4 vertical, apaisada y tamaño carta pequeño."""
    sizes = [(595.0, 842.0), (842.0, 595.0), (300.0, 400.0)]
    doc = pymupdf.open()
    for number, (width, height) in enumerate(sizes, start=1):
        page = doc.new_page(width=width, height=height)
        page.insert_text((40, 60), page_marker(number), fontsize=16)
    return _save(doc, path)


def make_encrypted_pdf(path: Path, password: str = DEFAULT_PASSWORD, pages: int = 1) -> Path:
    """PDF cifrado con AES-256 que exige contraseña para abrirse."""
    _check(pages)
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_text((72, 100), page_marker(number), fontsize=18)
    return _save(
        doc, path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password + "!"
    )


def make_damaged_pdf(path: Path) -> Path:
    """Archivo con firma ``%PDF-`` pero cuerpo aleatorio: no se puede interpretar como PDF."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.7\n" + os.urandom(256))
    return path


def make_truncated_pdf(path: Path, pages: int = 3, cut: int = 300) -> Path:
    """PDF válido al que se le recorta el final: estructura interna inconsistente."""
    good = make_text_pdf(path.with_name("_completo_" + path.name), pages)
    data = good.read_bytes()
    good.unlink()
    path.write_bytes(data[:-cut])
    return path


def make_javascript_pdf(path: Path) -> Path:
    """PDF con una acción JavaScript al abrir y un enlace externo, para comprobar que no se ejecutan."""
    doc = pymupdf.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    page.insert_text((72, 100), page_marker(1), fontsize=18)
    page.insert_link(
        {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 80, 200, 110), "uri": "http://ejemplo.invalid/x"}
    )
    action = "<</S/JavaScript/JS(app.launchURL\\('http://ejemplo.invalid/js'\\);)>>"
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", action)
    return _save(doc, path)
