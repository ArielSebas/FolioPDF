"""Localiza el Tesseract portable para las pruebas que lo necesitan.

Orden: ``FOLIO_TESSERACT``/``FOLIO_TESSDATA``, ``third_party/tesseract`` del repositorio y el
``PATH``. Devuelve ``(binario, tessdata)`` o el motivo por el que no se puede usar.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REQUIRED_LANGUAGES = ("spa", "eng")


def locate_tesseract() -> tuple[Path, Path] | str:
    candidates: list[Path] = []
    if os.environ.get("FOLIO_TESSERACT"):
        candidates.append(Path(os.environ["FOLIO_TESSERACT"]))
    candidates.extend((REPO_ROOT / "third_party" / "tesseract").glob("tesseract*.exe"))
    found = shutil.which("tesseract")
    if found:
        candidates.append(Path(found))
    exe = next((c for c in candidates if c.is_file()), None)
    if exe is None:
        return "Tesseract no está instalado (FOLIO_TESSERACT, third_party/tesseract o PATH)"
    options = [
        os.environ.get("FOLIO_TESSDATA"),
        exe.parent / "tessdata",
        REPO_ROOT / "third_party" / "tesseract" / "tessdata",
    ]
    for option in options:
        if option and Path(option).is_dir():
            tessdata = Path(option)
            missing = [
                lang
                for lang in REQUIRED_LANGUAGES
                if not (tessdata / f"{lang}.traineddata").is_file()
                or (tessdata / f"{lang}.traineddata").stat().st_size == 0
            ]
            if not missing:
                return exe, tessdata
            return f"faltan los datos de idioma {missing} en {tessdata}"
    return f"no se encontró la carpeta tessdata junto a {exe}"
