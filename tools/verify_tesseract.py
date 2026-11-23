"""Verifica el binario de Tesseract portable que usara ``TesseractOcrAdapter``.

Uso: ``python tools/verify_tesseract.py [ruta_tesseract.exe] [ruta_tessdata]``.
Sin argumentos busca, en orden: variables ``FOLIO_TESSERACT``/``FOLIO_TESSDATA``,
``third_party/tesseract/`` del repositorio y el ``PATH``. Si Tesseract no esta instalado
termina con codigo 0 y un aviso claro (el OCR es opcional hasta empaquetarlo).

Que comprueba: ``--version`` y codigo de salida, idiomas ``spa`` y ``eng`` disponibles
(``--list-langs``), y OCR de una imagen sintetica con ``--dpi 300 -l spa+eng`` y salida
``tsv`` (columnas, coordenadas en pixeles de la imagen y confianza).

Argumentos fijados para el adaptador (contrato de Tesseract 4/5; confirmados en cada
entorno donde se ejecuta este script):
- Lista de argumentos, nunca ``shell=True``:
  ``[exe, imagen.png, "stdout", "--tessdata-dir", tessdata, "--dpi", "300", "-l", "spa+eng", "tsv"]``
- ``tsv`` imprime 12 columnas: level, page_num, block_num, par_num, line_num, word_num,
  left, top, width, height, conf, text. Las coordenadas son pixeles de la imagen de
  entrada; a 300 DPI, pt = px * 72 / 300. Las palabras son filas de level 5 con texto no vacio.
- Codigo de salida 0 = exito; distinto de 0 = fallo (stderr contiene el motivo).
- Hallazgos de este entorno: ver la salida del script; sin Tesseract instalado solo se
  puede confirmar la ruta de aviso.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TSV_COLUMNS = ["level", "page_num", "block_num", "par_num", "line_num", "word_num",
               "left", "top", "width", "height", "conf", "text"]
TIMEOUT_SECONDS = 60


def find_executable(arg: str | None) -> Path | None:
    candidates: list[Path] = []
    if arg:
        candidates.append(Path(arg))
    if os.environ.get("FOLIO_TESSERACT"):
        candidates.append(Path(os.environ["FOLIO_TESSERACT"]))
    candidates.extend((REPO_ROOT / "third_party" / "tesseract").glob("tesseract*.exe"))
    found = shutil.which("tesseract")
    if found:
        candidates.append(Path(found))
    for c in candidates:
        if c.is_file():
            return c
    return None


def find_tessdata(exe: Path, arg: str | None) -> Path | None:
    for c in (arg, os.environ.get("FOLIO_TESSDATA")):
        if c and Path(c).is_dir():
            return Path(c)
    for c in (exe.parent / "tessdata", REPO_ROOT / "third_party" / "tesseract" / "tessdata"):
        if c.is_dir():
            return c
    return None


def run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=TIMEOUT_SECONDS, check=False)


def make_image(path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=200)
    page.insert_text((40, 100), "Hola mundo FolioPDF 2024", fontsize=28)
    page.get_pixmap(dpi=300).save(str(path))
    doc.close()


def main() -> int:
    exe = find_executable(sys.argv[1] if len(sys.argv) > 1 else None)
    if exe is None:
        print("AVISO: Tesseract no esta instalado ni configurado (FOLIO_TESSERACT, "
              "third_party/tesseract o PATH). No se puede verificar el OCR todavia; "
              "no es un error.")
        return 0
    tessdata = find_tessdata(exe, sys.argv[2] if len(sys.argv) > 2 else None)
    print(f"Binario: {exe}")
    print(f"tessdata: {tessdata}")
    if tessdata is None:
        print("ERROR: no se encontro la carpeta tessdata (pasala como segundo argumento).")
        return 1
    ok = True

    version = run([str(exe), "--version"])
    first = (version.stdout or version.stderr).splitlines()[:1]
    print(f"[version] codigo de salida={version.returncode} {first}")
    ok &= version.returncode == 0

    langs = run([str(exe), "--tessdata-dir", str(tessdata), "--list-langs"])
    available = set(langs.stdout.split())
    missing = {"spa", "eng"} - available
    print(f"[idiomas] codigo={langs.returncode} spa+eng disponibles={not missing} faltan={sorted(missing)}")
    ok &= langs.returncode == 0 and not missing

    with tempfile.TemporaryDirectory(prefix="folio_verify_tess_") as tmp:
        image = Path(tmp) / "muestra.png"
        make_image(image)
        result = run([str(exe), str(image), "stdout", "--tessdata-dir", str(tessdata),
                      "--dpi", "300", "-l", "spa+eng", "tsv"])
    print(f"[tsv] codigo de salida={result.returncode}")
    if result.returncode != 0:
        print(f"ERROR: {result.stderr.strip()[:300]}")
        return 1
    lines = result.stdout.splitlines()
    header = lines[0].split("\t") if lines else []
    print(f"[tsv] columnas correctas={header == TSV_COLUMNS}")
    ok &= header == TSV_COLUMNS
    words = []
    for row in lines[1:]:
        cols = row.split("\t")
        if len(cols) == 12 and cols[0] == "5" and cols[11].strip():
            words.append((cols[11], int(cols[6]), int(cols[7]), int(cols[8]), int(cols[9]), cols[10]))
    for w in words:
        print(f"[tsv] palabra={w[0]!r} left={w[1]} top={w[2]} w={w[3]} h={w[4]} conf={w[5]}")
    in_bounds = all(0 <= w[1] and w[1] + w[3] <= 2480 + 5 for w in words)
    print(f"[tsv] palabras={len(words)} coordenadas en pixeles dentro de la imagen (2480 px)={in_bounds}")
    ok &= bool(words) and in_bounds
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
