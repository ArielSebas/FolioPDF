"""Archivos que acompañan al ejecutable de FolioPDF (fuente única para PyInstaller y Nuitka).

- Tesseract portable: ``third_party/tesseract`` completo, pero de ``tessdata`` solo los idiomas
  ``spa`` y ``eng`` (``tessdata_fast``) más ``configs``/``tessconfigs`` (``configs/tsv`` es
  necesario para la salida ``tsv`` que usa el adaptador) y la carpeta ``licenses``.
- Estilos QSS: ``src/ui/styles/*.qss`` -> ``ui/styles``.
- Ícono de la app: ``src/ui/resources/FolioPDF.ico`` y ``FolioPDF.png`` -> ``ui/resources``.
- Valores por defecto empaquetados: ``config/folio.defaults.json`` -> ``config``.
- Avisos de terceros: ``packaging/THIRD_PARTY_NOTICES.txt`` -> raíz de la aplicación.
- Licencia de FolioPDF (GNU AGPL-3.0): ``LICENSE`` -> raíz de la aplicación.

Comprobaciones de Tesseract:
- Estructura (siempre): ``tesseract.exe`` y al menos una DLL no vacíos, ``spa``/``eng`` no
  vacíos y ``tessdata/configs/tsv``. Si ``third_party/tesseract.sha256.json`` tiene un hash
  rellenado para un archivo, también debe coincidir.
- Publicación (``--require-tesseract``): además, ``licenses/`` con al menos un archivo no vacío y
  un SHA-256 rellenado y correcto para ``tesseract.exe``, ``spa``, ``eng`` y cada DLL.
- Paquete compilado (``verify-dist``): la copia de Tesseract que quedó dentro de la carpeta de
  salida tiene los mismos SHA-256 del manifiesto y ningún ``.exe``/``.dll`` que no figure en él.

Uso desde los scripts de compilación:
    python packaging/bundle_files.py check [--require-tesseract]
    python packaging/bundle_files.py hashes [--write]
    python packaging/bundle_files.py verify-dist <carpeta del paquete> [--require-tesseract]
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
"""Archivos que siempre llevan hash; ``manifest_keys`` añade además cada DLL."""
DIST_TESSERACT_DIRS = (Path("_internal") / TESSERACT_DIR, TESSERACT_DIR)
"""Dónde queda Tesseract dentro del paquete: PyInstaller (``_internal``) o Nuitka (raíz)."""
STYLES_DIR = Path("src") / "ui" / "styles"
RESOURCES_DIR = Path("src") / "ui" / "resources"
ICON_FILES = (
    "FolioPDF.ico",
    "FolioPDF.png",
    *(
        f"spin_{direction}{variant}{state}{scale}.png"  # flechas del QSpinBox que usa folio.qss
        for direction in ("up", "down")
        for variant in ("", "_dark")  # tema claro y tema oscuro
        for state in ("", "_disabled")
        for scale in ("", "@2x")
    ),
)
DEFAULTS_FILE = Path("config") / "folio.defaults.json"
NOTICES_FILE = Path("packaging") / "THIRD_PARTY_NOTICES.txt"
LICENSE_FILE = Path("LICENSE")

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
    for name in ICON_FILES:
        icon = root / RESOURCES_DIR / name
        if icon.is_file():
            files.append((icon, Path("ui") / "resources" / name))
    defaults = root / DEFAULTS_FILE
    if defaults.is_file():
        files.append((defaults, DEFAULTS_FILE))
    notices = root / NOTICES_FILE
    if notices.is_file():
        files.append((notices, Path(NOTICES_FILE.name)))
    license_file = root / LICENSE_FILE
    if license_file.is_file():
        files.append((license_file, Path(LICENSE_FILE.name)))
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
    return [key for key in manifest_keys(root) if not manifest.get(key)]


def manifest_keys(root: Path = ROOT) -> list[str]:
    """Archivos de Tesseract que deben tener hash: ``tesseract.exe``, ``spa``, ``eng`` y las DLL."""
    return _keys_in(root / TESSERACT_DIR)


def _keys_in(base: Path) -> list[str]:
    dlls = sorted(path.name for path in base.glob("*.dll") if path.is_file()) if base.is_dir() else []
    return [MANIFEST_KEYS[0], *dlls, *MANIFEST_KEYS[1:]]


def current_hashes(root: Path = ROOT) -> dict[str, str]:
    base = root / TESSERACT_DIR
    return {key: sha256_of(base / key) for key in manifest_keys(root) if (base / key).is_file()}


def write_manifest(root: Path = ROOT) -> dict[str, str]:
    """Rellena el manifiesto con los hashes de los archivos actuales (conserva las instrucciones)."""
    path = root / MANIFEST_FILE
    data: dict[str, object] = {}
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    hashes = current_hashes(root)
    data["sha256"] = {key: hashes.get(key, "") for key in manifest_keys(root)}
    path.parent.mkdir(parents=True, exist_ok=True)
    # newline="\n": LF en cualquier sistema (el repositorio usa LF).
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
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


def unverified_problems(root: Path = ROOT) -> list[str]:
    """Archivos sin hash en el manifiesto: en una compilación de publicación es un error."""
    return [
        f"{TESSERACT_DIR / key} no tiene SHA-256 en {MANIFEST_FILE} "
        f"(rellénalo con: python packaging\\bundle_files.py hashes --write)"
        for key in unverified_files(root)
    ]


def release_problems(root: Path = ROOT) -> list[str]:
    """Lo que exige una compilación de publicación (``--require-tesseract``)."""
    problems = tesseract_problems(root)
    if problems and problems[0].startswith(f"falta {TESSERACT_DIR / TESSERACT_EXE}"):
        return problems
    return problems + unverified_problems(root) + license_problems(root)


def dist_problems(dist: Path, root: Path = ROOT, *, require: bool = True) -> list[str]:
    """Compara la copia de Tesseract dentro del paquete ``dist`` con el manifiesto.

    Con ``require`` el paquete debe incluir Tesseract y todos sus hashes deben estar rellenados;
    sin ``require`` un paquete sin Tesseract (compilación sin OCR) es válido.
    """
    base = next((dist / rel for rel in DIST_TESSERACT_DIRS if (dist / rel).is_dir()), None)
    if base is None:
        return [f"el paquete no incluye {TESSERACT_DIR}"] if require else []
    try:
        manifest = load_manifest(root)
    except ValueError as error:
        return [str(error)]
    problems: list[str] = []
    packaged = _keys_in(base)
    for key in packaged:
        path = base / key
        expected = manifest.get(key, "")
        if not path.is_file():
            problems.append(f"falta {key} en el paquete")
        elif not expected:
            if require:
                problems.append(f"{key} no tiene SHA-256 en {MANIFEST_FILE}")
        elif not _SHA256.fullmatch(expected) or sha256_of(path) != expected.upper():
            problems.append(f"el SHA-256 de {key} en el paquete no coincide con {MANIFEST_FILE}")
    for key in manifest:
        if key.lower().endswith(".dll") and key not in packaged and manifest[key]:
            problems.append(f"falta {key} en el paquete (figura en {MANIFEST_FILE})")
    for path in sorted(base.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".exe", ".dll"}:
            relative = path.relative_to(base).as_posix()
            if relative not in manifest:
                problems.append(f"el paquete incluye {relative}, que no figura en {MANIFEST_FILE}")
    return problems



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


def _verify_dist(root: Path, dist: Path, require: bool) -> int:
    if not dist.is_dir():
        print(f"ERROR: no existe la carpeta del paquete: {dist}")
        return 1
    problems = dist_problems(dist, root, require=require)
    for problem in problems:
        print(f"ERROR: paquete: {problem}")
    if problems:
        return 1
    print(f"Paquete {dist.name}: Tesseract coincide con {MANIFEST_FILE}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Archivos que se empaquetan con FolioPDF")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="comprueba Tesseract y lista los recursos")
    check.add_argument("--require-tesseract", action="store_true")
    verify = commands.add_parser(
        "verify-dist", help="comprueba la copia de Tesseract dentro de un paquete compilado"
    )
    verify.add_argument("dist", type=Path)
    verify.add_argument("--require-tesseract", action="store_true")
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
    if args.command == "verify-dist":
        return _verify_dist(root, args.dist, args.require_tesseract)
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
