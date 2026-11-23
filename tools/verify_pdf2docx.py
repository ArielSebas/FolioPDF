"""Verifica pdf2docx: subconjunto de paginas (`pages`) y conversion por lotes.

Uso: ``python tools/verify_pdf2docx.py``. Genera un PDF sintetico en un directorio
temporal, convierte subconjuntos con ``Converter.convert(docx, pages=[...])`` y mide
el tiempo por lote para fijar el tamano de lote por defecto del adaptador.

Hallazgos (pdf2docx 0.5.x, PyMuPDF del proyecto, Windows, PDF sintetico de 10 paginas):
- ``Converter(pdf).convert(docx, pages=[...])`` acepta una lista de indices base 0 y el
  .docx resultante contiene solo esas paginas (verificado con marcas de texto por pagina).
  Hay que llamar a ``Converter.close()`` en ``finally``.
- No ofrece cancelacion interna: el token solo puede evaluarse entre llamadas a ``convert``.
- Coste fijo por lote (abrir y analizar el documento): 10 lotes de 1 pagina tardan 0.59s
  frente a 0.33s en un solo lote; el peor lote de 1 pagina fue 0.09s, de 10 paginas 0.33s.
- Tamano de lote por defecto fijado: **1** (coincide con el diseno). Con un margen x50 para
  paginas reales pesadas, el lote de 1 pagina es el unico que cancela claramente en menos
  de 5s (12.5); el de 2 queda en el limite y varia entre ejecuciones.
  El adaptador lo expone como parametro configurable.
- pdf2docx emite mucho log por ``logging``; el adaptador debe silenciarlo.
"""
from __future__ import annotations

import logging
import sys
import tempfile
import time
import warnings
from pathlib import Path

TOTAL_PAGES = 10
CANCEL_BUDGET_SECONDS = 5.0  # requisito 12.5
REAL_PAGE_FACTOR = 50  # margen para paginas reales mucho mas pesadas que las sinteticas


def make_pdf(path: Path, pages: int) -> None:
    import pymupdf

    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 100), f"MARCA_PAGINA_{i + 1:02d}", fontsize=18)
        for line in range(25):
            page.insert_text((72, 140 + line * 14), f"Linea {line} de la pagina {i + 1}: texto de prueba.", fontsize=10)
    doc.save(str(path))
    doc.close()


def docx_text(path: Path) -> str:
    import zipfile
    import re

    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))


def convert(pdf: Path, out: Path, pages: list[int]) -> float:
    from pdf2docx import Converter

    start = time.perf_counter()
    cv = Converter(str(pdf))
    try:
        cv.convert(str(out), pages=pages)
    finally:
        cv.close()
    return time.perf_counter() - start


def main() -> int:
    warnings.filterwarnings("ignore")
    logging.disable(logging.CRITICAL)  # pdf2docx es muy verboso
    try:
        import pdf2docx  # noqa: F401
        import pymupdf  # noqa: F401
    except ImportError as exc:
        print(f"AVISO: falta una dependencia ({exc}). Instala las dependencias del proyecto.")
        return 0
    ok = True
    with tempfile.TemporaryDirectory(prefix="folio_verify_docx_") as tmp:
        base = Path(tmp)
        pdf = base / "origen.pdf"
        make_pdf(pdf, TOTAL_PAGES)

        # 1. Subconjunto de paginas (indices base 0).
        subset = [2, 3, 4]
        out = base / "subset.docx"
        elapsed = convert(pdf, out, subset)
        text = docx_text(out)
        expected = {f"MARCA_PAGINA_{i + 1:02d}" for i in subset}
        present = {f"MARCA_PAGINA_{i + 1:02d}" for i in range(TOTAL_PAGES) if f"MARCA_PAGINA_{i + 1:02d}" in text}
        print(f"[pages] subconjunto {subset} (indices base 0): {elapsed:.2f}s, presentes={sorted(present)}")
        if present != expected:
            ok = False
            print("FALLO: el .docx no contiene exactamente las paginas pedidas")
        else:
            print("OK: el parametro `pages` convierte solo el subconjunto (indices base 0)")

        # 2. Lotes: tiempo por lote para varios tamanos.
        worst: dict[int, float] = {}
        for batch in (1, 2, 5, 10):
            times: list[float] = []
            for first in range(0, TOTAL_PAGES, batch):
                idx = list(range(first, min(first + batch, TOTAL_PAGES)))
                times.append(convert(pdf, base / f"lote_{batch}_{first}.docx", idx))
            worst[batch] = max(times)
            print(f"[lotes] tamano {batch}: {len(times)} lotes, total {sum(times):.2f}s, peor lote {max(times):.2f}s")

        # 3. Tamano por defecto fijo: 1. Las paginas reales (imagenes, tablas) cuestan mucho
        # mas que las sinteticas y los tiempos varian entre ejecuciones; con lotes de 2 el
        # margen queda en el limite de cancelacion, por eso no se calcula automaticamente.
        fits = worst[1] * REAL_PAGE_FACTOR <= CANCEL_BUDGET_SECONDS
        estado = "cabe" if fits else "NO cabe"
        print(f"[lotes] TAMANO DE LOTE RECOMENDADO: 1 (peor lote de 1 pagina x{REAL_PAGE_FACTOR} "
              f"{estado} en {CANCEL_BUDGET_SECONDS:.0f}s; limite 12.5)")
        print("[lotes] El token de cancelacion solo puede evaluarse entre llamadas a convert().")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())


