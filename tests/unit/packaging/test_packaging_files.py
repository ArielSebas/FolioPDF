"""Pruebas de los archivos de empaquetado (28.4).

- Ningún archivo de empaquetado pide un único ejecutable autoextraíble.
- Ninguno contiene patrones de secretos (los mismos que se buscan en ``src/``).
- La receta de PyInstaller es Python válido y genera carpeta, sin consola en la app y sin UPX.
- Los scripts de PowerShell se analizan sin errores y están en UTF-8 con BOM.
- El instalador usa la versión de ``folio_app`` y la asociación "Abrir con".
- ``bundle_files`` incluye solo los idiomas ``spa``/``eng`` de Tesseract.
"""
from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from folio_app import __version__
from tests.unit.architecture.test_security_static import SECRET_PATTERNS

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "packaging" / "pyinstaller" / "folio.spec"
ISS = ROOT / "packaging" / "installer" / "folio.iss"
LAUNCHER = ROOT / "packaging" / "folio_launcher.py"
BUNDLE = ROOT / "packaging" / "bundle_files.py"
SCRIPTS = [
    ROOT / "scripts" / "build_pyinstaller.ps1",
    ROOT / "scripts" / "build_nuitka.ps1",
    ROOT / "scripts" / "build_installer.ps1",
    ROOT / "scripts" / "prepare_tesseract.ps1",
]
ALL_FILES = [SPEC, ISS, LAUNCHER, BUNDLE, *SCRIPTS]

sys.path.insert(0, str(ROOT / "packaging"))
import bundle_files  # noqa: E402


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def test_all_packaging_files_exist() -> None:
    assert [p for p in ALL_FILES if not p.is_file()] == []


@pytest.mark.parametrize("path", ALL_FILES, ids=lambda p: p.name)
def test_no_single_file_mode(path: Path) -> None:
    content = text(path)
    assert not re.search(r"(?i)one-?file", content)
    assert not re.search(r"(?i)\B-F\b", content)  # forma corta de PyInstaller


@pytest.mark.parametrize("path", ALL_FILES, ids=lambda p: p.name)
def test_no_secret_patterns(path: Path) -> None:
    hits = [
        f"{number}: {label}"
        for number, line in enumerate(text(path).splitlines(), start=1)
        for label, pattern in SECRET_PATTERNS.items()
        if pattern.search(line)
    ]
    assert hits == []


@pytest.mark.parametrize("path", ALL_FILES, ids=lambda p: p.name)
def test_no_email_addresses(path: Path) -> None:
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text(path))


# --- PyInstaller --------------------------------------------------------------------------------


def spec_calls(name: str) -> list[ast.Call]:
    tree = ast.parse(text(SPEC))
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name
    ]


def keyword(call: ast.Call, name: str) -> object:
    for item in call.keywords:
        if item.arg == name and isinstance(item.value, ast.Constant):
            return item.value.value
    return None


def test_spec_builds_a_folder_with_gui_and_cli_executables() -> None:
    exes = spec_calls("EXE")
    assert len(exes) == 2
    assert all(keyword(exe, "exclude_binaries") is True for exe in exes)  # carpeta, no un solo .exe
    assert all(keyword(exe, "upx") is False for exe in exes)
    assert sorted(keyword(exe, "console") for exe in exes) == [False, True]  # type: ignore[type-var]
    assert len(spec_calls("COLLECT")) == 1


def test_spec_uses_shared_bundle_list_and_excludes_network_modules() -> None:
    content = text(SPEC)
    assert "from bundle_files import bundle_files" in content
    assert 'collect_data_files("docx")' in content
    for module in ("PySide6.QtNetwork", "PySide6.QtWebEngineCore", "tkinter"):
        assert f'"{module}"' in content


def test_spec_excludes_mypy_and_filters_mupdf_devel_and_pymupdf_layout_from_the_bundle() -> None:
    tree = ast.parse(text(SPEC))
    excludes: list[object] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "excludes" for target in node.targets
        ):
            assert isinstance(node.value, ast.List)
            excludes = [item.value for item in node.value.elts if isinstance(item, ast.Constant)]
    assert "mypy" in excludes and "mypyc" in excludes and "pymupdf.layout" in excludes
    assert "mypy_extensions" not in excludes
    assert "PySide6.QtPrintSupport" not in excludes

    content = text(SPEC)
    assert "a.datas[:] = [entry for entry in a.datas if not _is_excluded_pymupdf_entry(entry)]" in content
    assert "a.binaries[:] = [entry for entry in a.binaries if not _is_excluded_pymupdf_entry(entry)]" in content

    # El helper se ejecuta de verdad: detecta el segmento en destino u origen, sin distinguir mayúsculas.
    helper = next(
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_is_excluded_pymupdf_entry"
    )
    namespace: dict[str, object] = {"PureWindowsPath": __import__("pathlib").PureWindowsPath}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(SPEC), "exec"), namespace)  # noqa: S102
    is_devel = namespace["_is_excluded_pymupdf_entry"]
    assert callable(is_devel)
    assert is_devel(("pymupdf/mupdf-devel/include/mupdf.h", "C:/x/mupdf.h", "DATA"))
    assert is_devel(("a.dll", "C:\\env\\pymupdf\\MuPDF-Devel\\lib\\a.dll", "BINARY"))
    layout = "pymupdf/layout/resources/onnx/layout_imf1.onnx"
    assert is_devel((layout, "C:/x/model.onnx", "DATA"))  # en destino
    assert is_devel(("model.onnx", "C:/env/" + layout, "DATA"))  # en origen
    assert is_devel(("pymupdf\\layout\\a.onnx", "C:\\x\\a.onnx", "DATA"))
    assert is_devel(("a.onnx", "C:\\env\\PyMuPDF\\Layout\\a.onnx", "DATA"))
    assert not is_devel(("PySide6/layout/ejemplo.dat", "C:/env/PySide6/layout/ejemplo.dat", "DATA"))
    assert not is_devel(("layout/a.dat", "C:/x/layout/a.dat", "DATA"))
    assert not is_devel(("pymupdf/_mupdf.pyd", "C:/env/pymupdf/_mupdf.pyd", "EXTENSION"))
    assert not is_devel(("pymupdf/mupdfcpp64.dll", "C:/env/pymupdf/mupdfcpp64.dll", "BINARY"))
    assert not is_devel(("mupdf-devel-notes.txt", "C:/env/notes.txt", "DATA"))


def test_launcher_runs_main_and_guards_missing_streams() -> None:
    content = text(LAUNCHER)
    assert "from folio_app.__main__ import main" in content
    assert "os.devnull" in content
    ast.parse(content)


# --- Nuitka y PowerShell --------------------------------------------------------------------------


def test_nuitka_script_is_standalone_with_same_resources() -> None:
    content = text(SCRIPTS[1])
    assert "'--standalone'" in content
    assert "bundle_files.py') stage" in content
    assert "--include-raw-dir=$Stage=." in content
    assert "'--include-package-data=docx'" in content
    assert "'--enable-plugin=pyside6'" in content


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_powershell_scripts_are_strict_and_utf8_with_bom(path: Path) -> None:
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")  # Windows PowerShell 5.1 lee tildes
    content = text(path)
    assert "$ErrorActionPreference = 'Stop'" in content
    assert "Set-StrictMode -Version Latest" in content
    assert "Invoke-Expression" not in content and "iex " not in content


@pytest.mark.skipif(shutil.which("powershell") is None, reason="requiere Windows PowerShell")
@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_powershell_scripts_parse_without_errors(path: Path) -> None:
    command = (
        "$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{path}', [ref]$null, [ref]$e); $e.Count"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"


# --- Inno Setup ---------------------------------------------------------------------------------


def test_installer_default_version_matches_app_version() -> None:
    match = re.search(r'#define AppVersion "([^"]+)"', text(ISS))
    assert match is not None and match.group(1) == __version__


def test_installer_settings() -> None:
    content = text(ISS)
    for setting in (
        "PrivilegesRequired=lowest",
        "ChangesAssociations=yes",
        "ArchitecturesInstallIn64BitMode=x64compatible",
        'Source: "{#SourceDir}\\*"',
        "recursesubdirs",
        r"Software\Classes\.pdf\OpenWithProgids",
        '"""{app}\\{#AppExe}"" ""%1"""',
        'MessagesFile: "compiler:Languages\\Spanish.isl"',
    ):
        assert setting in content, setting
    assert re.search(r"AppId=\{\{[0-9A-F-]{36}\}", content)
    assert "{userappdata}" not in content  # la configuración de la persona no se borra


def test_installer_does_not_replace_default_pdf_program() -> None:
    content = text(ISS)
    assert not re.search(r'Subkey: "Software\\Classes\\\.pdf"; ValueType: string; ValueName: ""', content)


# --- bundle_files ---------------------------------------------------------------------------------


def make_tree(root: Path) -> None:
    tess = root / "third_party" / "tesseract"
    (tess / "tessdata" / "configs").mkdir(parents=True)
    (tess / "tesseract.exe").write_bytes(b"MZ")
    (tess / "libtesseract-5.dll").write_bytes(b"dll")
    for language in ("spa", "eng", "fra", "deu"):
        (tess / "tessdata" / f"{language}.traineddata").write_bytes(b"datos")
    (tess / "tessdata" / "configs" / "tsv").write_text("tessedit_create_tsv 1", encoding="utf-8")
    (root / "src" / "ui" / "styles").mkdir(parents=True)
    (root / "src" / "ui" / "styles" / "folio.qss").write_text("QWidget {}", encoding="utf-8")
    (root / "config").mkdir()
    (root / "config" / "folio.defaults.json").write_text("{}", encoding="utf-8")


def test_bundle_includes_only_spanish_and_english_language_data(tmp_path: Path) -> None:
    make_tree(tmp_path)
    destinations = {str(rel).replace("\\", "/") for _, rel in bundle_files.bundle_files(tmp_path)}
    assert destinations == {
        "third_party/tesseract/tesseract.exe",
        "third_party/tesseract/libtesseract-5.dll",
        "third_party/tesseract/tessdata/spa.traineddata",
        "third_party/tesseract/tessdata/eng.traineddata",
        "third_party/tesseract/tessdata/configs/tsv",
        "ui/styles/folio.qss",
        "config/folio.defaults.json",
    }
    assert bundle_files.tesseract_problems(tmp_path) == []


def test_bundle_without_tesseract_still_includes_resources(tmp_path: Path) -> None:
    make_tree(tmp_path)
    shutil.rmtree(tmp_path / "third_party")
    assert len(bundle_files.bundle_files(tmp_path)) == 2
    [problem] = bundle_files.tesseract_problems(tmp_path)
    assert problem.startswith("falta") and problem.endswith("tesseract.exe")


def test_tesseract_problems_report_missing_languages_and_tsv_config(tmp_path: Path) -> None:
    make_tree(tmp_path)
    tessdata = tmp_path / "third_party" / "tesseract" / "tessdata"
    (tessdata / "eng.traineddata").write_bytes(b"")
    (tessdata / "configs" / "tsv").unlink()
    problems = bundle_files.tesseract_problems(tmp_path)
    assert len(problems) == 2
    assert "eng.traineddata" in problems[0] and "tsv" in problems[1]


def test_stage_copies_files_only_inside_build(tmp_path: Path) -> None:
    make_tree(tmp_path)
    dest = tmp_path / "build" / "nuitka" / "recursos"
    assert bundle_files.stage(dest, root=tmp_path) == 7
    assert (dest / "third_party" / "tesseract" / "tessdata" / "spa.traineddata").is_file()
    assert not (dest / "third_party" / "tesseract" / "tessdata" / "fra.traineddata").exists()
    assert bundle_files.stage(dest, root=tmp_path) == 7  # repetible
    with pytest.raises(ValueError):
        bundle_files.stage(tmp_path / "fuera de build", root=tmp_path)


def test_check_command_without_tesseract(capsys: pytest.CaptureFixture[str]) -> None:
    if not bundle_files.tesseract_problems():
        pytest.skip("Tesseract portable ya está en third_party/tesseract")
    assert bundle_files.main(["check"]) == 0
    assert bundle_files.main(["check", "--require-tesseract"]) == 1
    assert "tessdata_fast" in capsys.readouterr().out


def test_build_installer_autodetects_iscc_per_user_and_keeps_the_override() -> None:
    content = text(ROOT / "scripts" / "build_installer.ps1")
    assert "[string]$Iscc" in content and "if (-not $Iscc)" in content  # -Iscc manda
    assert "Get-Command 'ISCC.exe'" in content
    assert "${env:ProgramFiles(x86)}" in content
    assert "Join-Path $env:LOCALAPPDATA 'Programs\\Inno Setup 6\\ISCC.exe'" in content
