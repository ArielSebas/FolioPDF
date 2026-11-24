"""Archivos que acompañan al ejecutable de FolioPDF (fuente única para PyInstaller y Nuitka).

- Tesseract portable: ``third_party/tesseract`` completo, pero de ``tessdata`` solo los idiomas
  ``spa`` y ``eng`` (``tessdata_fast``) más ``configs``/``tessconfigs`` (``configs/tsv`` es
  necesario para la salida ``tsv`` que usa el adaptador) y la carpeta ``licenses``.
- Estilos QSS: ``src/ui/styles/*.qss`` -> ``ui/styles``.
- Valores por defecto empaquetados: ``config/folio.defaults.json`` -> ``config``.
- Avisos de terceros: ``packaging/THIRD_PARTY_NOTICES.txt`` -> raíz de la aplicación.

Comprobaciones de Tesseract:
- Estructura (siempre): ``tesseract.exe`` y al menos una DLL no vacíos, ``spa``/``eng`` no
  vacíos y ``tessdata/configs/tsv``. Si ``third_party/tesseract.sha256.json`` tiene un hash
  rellenado para un archivo, también debe coincidir.
- Publicación (``--require-tesseract``): además, ``licenses/`` con al menos un archivo no vacío.

Uso desde los scripts de compilación:
    python packaging/bundle_files.py check [--require-tesseract]
    python packaging/bundle_files.py hashes [--write]
    python packaging/bundle_files.py stage <carpeta dentro de build/>
Solo usa la biblioteca estándar.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESSERACT_DIR = Path("third_party") / "tesseract"
TESSERACT_EXE = "tesseract.exe"
LANGUAGES = ("spa", "eng")
TSV_CONFIG = Path("tessdata") / "configs" / "tsv"
LICENSES_DIR = "licenses"
MANIFEST_FILE = Path("third_party") / "tesseract.sha256.json"
MANIFEST_KEYS = ("tesseract.exe", "tessdata/spa.traineddata", "tessdata/eng.traineddata")
STYLES_DIR = Path("src") / "ui" / "styles"
DEFAULTS_FILE = Path("config") / "folio.defaults.json"
NOTICES_FILE = Path("packaging") / "THIRD_PARTY_NOTICES.txt"

_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
_CHUNK = 1024 * 1024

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
    notices = root / NOTICES_FILE
    if notices.is_file():
        files.append((notices, Path(NOTICES_FILE.name)))
    return files


def bundle_files(root: Path = ROOT) -> list[BundleFile]:
    return tesseract_files(root) + resource_files(root)


# --- Manifiesto de SHA-256 -----------------------------------------------------------------------


def sha256_of(path: Path) -> str:
    """SHA-256 en hexadecimal en mayúsculas (como ``Get-FileHash``)."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def load_manifest(root: Path = ROOT) -> dict[str, str]:
    """Hashes esperados (``ruta relativa a third_party/tesseract`` -> hex). Vacío = sin verificar.

    Lanza ``ValueError`` si el archivo existe pero no es un manifiesto válido.
    """
    path = root / MANIFEST_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"{MANIFEST_FILE} no es JSON válido: {error}") from error
    hashes = data.get("sha256") if isinstance(data, dict) else None
    if not isinstance(hashes, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in hashes.items()
    ):
        raise ValueError(f'{MANIFEST_FILE} debe tener un objeto "sha256" con textos')
    return {key: value.strip() for key, value in hashes.items()}


def manifest_problems(root: Path = ROOT) -> list[str]:
    """Hashes rellenados que no son válidos o no coinciden con el archivo."""
    try:
        manifest = load_manifest(root)
    except ValueError as error:
        return [str(error)]
    base = root / TESSERACT_DIR
    problems: list[str] = []
    for relative, expected in manifest.items():
        if not expected:
            continue  # sin verificar todavía
        if not _SHA256.fullmatch(expected):
            problems.append(f"el hash de {relative} en {MANIFEST_FILE} no es un SHA-256 válido")
            continue
        path = base / relative
        if not path.is_file():
            problems.append(f"falta {TESSERACT_DIR / relative} (tiene hash en {MANIFEST_FILE})")
        elif sha256_of(path) != expected.upper():
            problems.append(f"el SHA-256 de {TESSERACT_DIR / relative} no coincide con {MANIFEST_FILE}")
    return problems


def unverified_files(root: Path = ROOT) -> list[str]:
    """Archivos del manifiesto sin hash rellenado (se avisa, no es un error)."""
    try:
        manifest = load_manifest(root)
    except ValueError:
        return []
    return [key for key in MANIFEST_KEYS if not manifest.get(key)]


def current_hashes(root: Path = ROOT) -> dict[str, str]:
    base = root / TESSERACT_DIR
    return {key: sha256_of(base / key) for key in MANIFEST_KEYS if (base / key).is_file()}


def write_manifest(root: Path = ROOT) -> dict[str, str]:
    """Rellena el manifiesto con los hashes de los archivos actuales (conserva las instrucciones)."""
    path = root / MANIFEST_FILE
    data: dict[str, object] = {}
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    hashes = current_hashes(root)
    data["sha256"] = {key: hashes.get(key, "") for key in MANIFEST_KEYS}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return hashes


# --- Comprobaciones ----------------------------------------------------------------------------


def _non_empty(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def tesseract_problems(root: Path = ROOT) -> list[str]:
    """Problemas de estructura del Tesseract portable; lista vacía si está completo."""
    base = root / TESSERACT_DIR
    exe = base / TESSERACT_EXE
    if not exe.is_file():
        return [f"falta {TESSERACT_DIR / TESSERACT_EXE}"]
    problems: list[str] = []
    if not _non_empty(exe):
        problems.append(f"está vacío {TESSERACT_DIR / TESSERACT_EXE}")
    if not any(_non_empty(dll) for dll in base.glob("*.dll")):
        problems.append(f"no hay ninguna DLL junto a {TESSERACT_DIR / TESSERACT_EXE}")
    for language in LANGUAGES:
        data = base / "tessdata" / f"{language}.traineddata"
        if not _non_empty(data):
            problems.append(f"falta o está vacío {TESSERACT_DIR / 'tessdata' / data.name}")
    if not (base / TSV_CONFIG).is_file():
        problems.append(f"falta {TESSERACT_DIR / TSV_CONFIG} (necesario para la salida tsv)")
    problems.extend(manifest_problems(root))
    return problems


def license_problems(root: Path = ROOT) -> list[str]:
    licenses = root / TESSERACT_DIR / LICENSES_DIR
    if not licenses.is_dir() or not any(_non_empty(p) for p in licenses.rglob("*")):
        return [f"falta {TESSERACT_DIR / LICENSES_DIR} con los textos de las licencias"]
    return []


def release_problems(root: Path = ROOT) -> list[str]:
    """Lo que exige una compilación de publicación (``--require-tesseract``)."""
    problems = tesseract_problems(root)
    if problems and problems[0].startswith(f"falta {TESSERACT_DIR / TESSERACT_EXE}"):
        return problems
    return problems + license_problems(root)


# --- Preparación --------------------------------------------------------------------------------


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


def _check(root: Path, require: bool) -> int:
    problems = release_problems(root) if require else tesseract_problems(root)
    if problems:
        level = "ERROR" if require else "AVISO"
        for problem in problems:
            print(f"{level}: Tesseract: {problem}")
        print(
            "Monta Tesseract portable y los datos 'tessdata_fast' (spa, eng) en "
            f"{TESSERACT_DIR} con scripts\\prepare_tesseract.ps1 (ver third_party\\README.md). "
            "Sin ellos la aplicación funciona, pero sin OCR."
        )
        if require:
            return 1
    else:
        print("Tesseract portable: completo (spa, eng, configs/tsv, DLL)")
        if not require:
            for problem in license_problems(root):
                print(f"AVISO: Tesseract: {problem}")
        for name in unverified_files(root):
            print(f"AVISO: {name} sin SHA-256 en {MANIFEST_FILE} (sin verificar)")
    print(f"Recursos a incluir: {len(bundle_files(root))} archivos")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Archivos que se empaquetan con FolioPDF")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="comprueba Tesseract y lista los recursos")
    check.add_argument("--require-tesseract", action="store_true")
    hashes = commands.add_parser("hashes", help="muestra los SHA-256 de los archivos de Tesseract")
    hashes.add_argument("--write", action="store_true", help=f"los guarda en {MANIFEST_FILE}")
    staging = commands.add_parser("stage", help="copia los recursos a una carpeta de build/")
    staging.add_argument("dest", type=Path)
    args = parser.parse_args(argv)
    root: Path = args.root

    if args.command == "stage":
        count = stage(args.dest, root)
        print(f"{count} archivos preparados en {args.dest}")
        return 0
    if args.command == "hashes":
        values = write_manifest(root) if args.write else current_hashes(root)
        if not values:
            print(f"No hay archivos de Tesseract en {TESSERACT_DIR}")
            return 1
        for name, value in values.items():
            print(f"{value}  {name}")
        if args.write:
            print(f"Guardados en {MANIFEST_FILE}")
        return 0
    return _check(root, args.require_tesseract)


if __name__ == "__main__":
    sys.exit(main())
