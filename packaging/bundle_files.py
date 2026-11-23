"""Archivos que acompañan al ejecutable de FolioPDF (fuente única para PyInstaller y Nuitka).

- Tesseract portable: ``third_party/tesseract`` completo, pero de ``tessdata`` solo los idiomas
  ``spa`` y ``eng`` (``tessdata_fast``) más ``configs``/``tessconfigs`` (``configs/tsv`` es
  necesario para la salida ``tsv`` que usa el adaptador).
- Estilos QSS: ``src/ui/styles/*.qss`` -> ``ui/styles``.
- Valores por defecto empaquetados: ``config/folio.defaults.json`` -> ``config``.

Uso desde los scripts de compilación:
    python packaging/bundle_files.py check [--require-tesseract]
    python packaging/bundle_files.py stage <carpeta dentro de build/>
Solo usa la biblioteca estándar.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESSERACT_DIR = Path("third_party") / "tesseract"
TESSERACT_EXE = "tesseract.exe"
LANGUAGES = ("spa", "eng")
TSV_CONFIG = Path("tessdata") / "configs" / "tsv"
STYLES_DIR = Path("src") / "ui" / "styles"
DEFAULTS_FILE = Path("config") / "folio.defaults.json"

BundleFile = tuple[Path, Path]  # (origen absoluto, destino relativo a la carpeta de la app)


def tesseract_files(root: Path = ROOT) -> list[BundleFile]:
    base = root / TESSERACT_DIR
    if not (base / TESSERACT_EXE).is_file():
        return []
    files: list[BundleFile] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(base)
        if relative.parts[0] == "tessdata" and path.suffix == ".traineddata":
            if len(relative.parts) != 2 or path.stem not in LANGUAGES:
                continue  # otros idiomas no se distribuyen
        files.append((path, TESSERACT_DIR / relative))
    return files


def resource_files(root: Path = ROOT) -> list[BundleFile]:
    files: list[BundleFile] = []
    styles = root / STYLES_DIR
    if styles.is_dir():
        files.extend((p, Path("ui") / "styles" / p.name) for p in sorted(styles.glob("*.qss")))
    defaults = root / DEFAULTS_FILE
    if defaults.is_file():
        files.append((defaults, DEFAULTS_FILE))
    return files


def bundle_files(root: Path = ROOT) -> list[BundleFile]:
    return tesseract_files(root) + resource_files(root)


def tesseract_problems(root: Path = ROOT) -> list[str]:
    """Problemas del Tesseract portable; lista vacía si está completo."""
    base = root / TESSERACT_DIR
    if not (base / TESSERACT_EXE).is_file():
        return [f"falta {TESSERACT_DIR / TESSERACT_EXE}"]
    problems: list[str] = []
    for language in LANGUAGES:
        data = base / "tessdata" / f"{language}.traineddata"
        if not data.is_file() or data.stat().st_size == 0:
            problems.append(f"falta o está vacío {TESSERACT_DIR / 'tessdata' / data.name}")
    if not (base / TSV_CONFIG).is_file():
        problems.append(f"falta {TESSERACT_DIR / TSV_CONFIG} (necesario para la salida tsv)")
    return problems


def stage(dest: Path, root: Path = ROOT) -> int:
    """Copia los archivos a ``dest`` (que debe estar dentro de ``build/``). Devuelve cuántos."""
    build = (root / "build").resolve()
    target = dest.resolve()
    if build not in target.parents:
        raise ValueError(f"la carpeta de preparación debe estar dentro de {build}")
    if target.exists():
        shutil.rmtree(target)
    files = bundle_files(root)
    for source, relative in files:
        out = target / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, out)
    target.mkdir(parents=True, exist_ok=True)
    return len(files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Archivos que se empaquetan con FolioPDF")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="comprueba Tesseract y lista los recursos")
    check.add_argument("--require-tesseract", action="store_true")
    staging = commands.add_parser("stage", help="copia los recursos a una carpeta de build/")
    staging.add_argument("dest", type=Path)
    args = parser.parse_args(argv)

    if args.command == "stage":
        count = stage(args.dest)
        print(f"{count} archivos preparados en {args.dest}")
        return 0

    problems = tesseract_problems()
    if problems:
        level = "ERROR" if args.require_tesseract else "AVISO"
        for problem in problems:
            print(f"{level}: Tesseract: {problem}")
        print(
            "Descarga Tesseract portable y los datos 'tessdata_fast' (spa, eng) en "
            f"{TESSERACT_DIR}. Sin ellos la aplicación funciona, pero sin OCR."
        )
        if args.require_tesseract:
            return 1
    else:
        print("Tesseract portable: completo (spa, eng, configs/tsv)")
    print(f"Recursos a incluir: {len(bundle_files())} archivos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
