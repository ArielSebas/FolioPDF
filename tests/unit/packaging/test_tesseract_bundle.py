"""Tesseract portable: estructura, licencias, manifiesto de SHA-256, avisos y Git."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packaging"))
import bundle_files  # noqa: E402

PREPARE = ROOT / "scripts" / "prepare_tesseract.ps1"
ISS = ROOT / "packaging" / "installer" / "folio.iss"


def make_tesseract(root: Path, *, licenses: bool = True) -> Path:
    base = root / "third_party" / "tesseract"
    (base / "tessdata" / "configs").mkdir(parents=True)
    (base / "tesseract.exe").write_bytes(b"MZ binario")
    (base / "libtesseract-5.dll").write_bytes(b"dll")
    (base / "libleptonica-6.dll").write_bytes(b"dll")
    for language in ("spa", "eng", "osd"):
        (base / "tessdata" / f"{language}.traineddata").write_bytes(f"datos {language}".encode())
    (base / "tessdata" / "configs" / "tsv").write_text("tessedit_create_tsv 1", encoding="utf-8")
    if licenses:
        (base / "licenses").mkdir()
        (base / "licenses" / "tesseract-LICENSE.txt").write_text("Apache License", encoding="utf-8")
    return base


def write_manifest(root: Path, hashes: dict[str, str]) -> Path:
    path = root / "third_party" / "tesseract.sha256.json"
    path.write_text(json.dumps({"_instrucciones": "x", "sha256": hashes}), encoding="utf-8")
    return path


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- Estructura y licencias -------------------------------------------------------------------


def test_complete_tree_passes_structure_and_release_checks(tmp_path: Path) -> None:
    make_tesseract(tmp_path)
    assert bundle_files.tesseract_problems(tmp_path) == []  # para desarrollo basta
    problems = bundle_files.release_problems(tmp_path)  # en publicación faltan los hashes
    assert len(problems) == len(bundle_files.manifest_keys(tmp_path)) == 5
    assert all("no tiene SHA-256" in problem for problem in problems)
    bundle_files.write_manifest(tmp_path)
    assert bundle_files.release_problems(tmp_path) == []


def test_release_requires_a_non_empty_licenses_folder(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path, licenses=False)
    bundle_files.write_manifest(tmp_path)
    assert bundle_files.tesseract_problems(tmp_path) == []  # para desarrollo basta
    [problem] = bundle_files.release_problems(tmp_path)
    assert "licenses" in problem
    (base / "licenses").mkdir()
    (base / "licenses" / "vacio.txt").write_bytes(b"")
    assert bundle_files.release_problems(tmp_path) == [problem]
    (base / "licenses" / "LICENSE").write_text("texto", encoding="utf-8")
    assert bundle_files.release_problems(tmp_path) == []


def test_empty_binary_missing_dlls_and_empty_languages_are_reported(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path)
    (base / "tesseract.exe").write_bytes(b"")
    for dll in base.glob("*.dll"):
        dll.unlink()
    (base / "tessdata" / "spa.traineddata").write_bytes(b"")
    problems = bundle_files.tesseract_problems(tmp_path)
    assert any("vacío" in p and "tesseract.exe" in p for p in problems)
    assert any("DLL" in p for p in problems)
    assert any("spa.traineddata" in p for p in problems)


def test_missing_binary_is_the_only_problem_reported(tmp_path: Path) -> None:
    (tmp_path / "third_party").mkdir()
    [problem] = bundle_files.release_problems(tmp_path)
    assert problem.startswith("falta") and problem.endswith("tesseract.exe")


def test_licenses_and_only_spa_eng_are_bundled(tmp_path: Path) -> None:
    make_tesseract(tmp_path)
    destinations = {str(rel).replace("\\", "/") for _, rel in bundle_files.tesseract_files(tmp_path)}
    assert "third_party/tesseract/licenses/tesseract-LICENSE.txt" in destinations
    assert "third_party/tesseract/tessdata/osd.traineddata" not in destinations
    assert {"third_party/tesseract/tessdata/spa.traineddata", "third_party/tesseract/tessdata/eng.traineddata"} <= destinations


# --- Manifiesto de SHA-256 --------------------------------------------------------------------


def test_empty_manifest_means_unverified_not_an_error_in_development(tmp_path: Path) -> None:
    make_tesseract(tmp_path)
    keys = bundle_files.manifest_keys(tmp_path)
    write_manifest(tmp_path, {key: "" for key in keys})
    assert bundle_files.tesseract_problems(tmp_path) == []
    assert bundle_files.unverified_files(tmp_path) == keys
    assert bundle_files.release_problems(tmp_path)  # pero una publicación sí falla


def test_matching_hashes_pass_and_mismatch_fails(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path)
    spa = base / "tessdata" / "spa.traineddata"
    write_manifest(tmp_path, {"tessdata/spa.traineddata": sha(spa).lower(), "tesseract.exe": ""})
    assert bundle_files.tesseract_problems(tmp_path) == []  # admite minúsculas
    spa.write_bytes(b"otro contenido")
    [problem] = bundle_files.tesseract_problems(tmp_path)
    assert "no coincide" in problem and "spa.traineddata" in problem


def test_invalid_hash_and_invalid_manifest_are_reported(tmp_path: Path) -> None:
    make_tesseract(tmp_path)
    write_manifest(tmp_path, {"tesseract.exe": "1234"})
    [problem] = bundle_files.tesseract_problems(tmp_path)
    assert "no es un SHA-256 válido" in problem
    (tmp_path / "third_party" / "tesseract.sha256.json").write_text("{no es json", encoding="utf-8")
    [problem] = bundle_files.tesseract_problems(tmp_path)
    assert "no es JSON válido" in problem
    write_manifest(tmp_path, {"tesseract.exe": 5})  # type: ignore[dict-item]
    [problem] = bundle_files.tesseract_problems(tmp_path)
    assert '"sha256"' in problem


def test_hash_of_a_missing_file_is_reported(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path)
    spa = base / "tessdata" / "spa.traineddata"
    write_manifest(tmp_path, {"tessdata/spa.traineddata": sha(spa)})
    spa.unlink()
    problems = bundle_files.tesseract_problems(tmp_path)
    assert any("falta" in p and "tiene hash" in p for p in problems)


def test_write_manifest_fills_real_hashes_and_keeps_instructions(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path)
    manifest = write_manifest(tmp_path, {key: "" for key in bundle_files.MANIFEST_KEYS})
    written = bundle_files.write_manifest(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data["_instrucciones"] == "x"
    assert data["sha256"]["tesseract.exe"] == sha(base / "tesseract.exe").upper()
    assert written == data["sha256"]
    assert bundle_files.unverified_files(tmp_path) == []
    assert bundle_files.tesseract_problems(tmp_path) == []


def test_sha256_matches_get_filehash_format(tmp_path: Path) -> None:
    path = tmp_path / "archivo.bin"
    path.write_bytes(b"FolioPDF")
    value = bundle_files.sha256_of(path)
    assert value == hashlib.sha256(b"FolioPDF").hexdigest().upper() and re.fullmatch(r"[0-9A-F]{64}", value)


def test_repository_manifest_covers_every_file_and_matches_the_local_copy() -> None:
    hashes = bundle_files.load_manifest(ROOT)
    assert set(bundle_files.MANIFEST_KEYS) <= set(hashes)
    assert all(re.fullmatch(r"[0-9A-Fa-f]{64}", value) for value in hashes.values())
    if (ROOT / "third_party" / "tesseract" / "tesseract.exe").is_file():
        # Con Tesseract montado: cada archivo (exe, spa, eng y todas las DLL) tiene su hash y coincide.
        assert bundle_files.unverified_files(ROOT) == []
        assert bundle_files.manifest_problems(ROOT) == []
        assert any(key.endswith(".dll") for key in hashes)


# --- Línea de órdenes ------------------------------------------------------------------------


def test_check_and_hashes_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = make_tesseract(tmp_path, licenses=False)
    root = ["--root", str(tmp_path)]
    assert bundle_files.main([*root, "check"]) == 0
    out = capsys.readouterr().out
    assert "completo" in out and "licenses" in out and "sin SHA-256" in out  # en desarrollo solo avisa
    assert bundle_files.main([*root, "check", "--require-tesseract"]) == 1
    out = capsys.readouterr().out
    assert "ERROR" in out and "SHA-256" in out
    (base / "licenses").mkdir()
    (base / "licenses" / "LICENSE").write_text("texto", encoding="utf-8")
    assert bundle_files.main([*root, "check", "--require-tesseract"]) == 1  # aún sin hashes
    capsys.readouterr()
    assert bundle_files.main([*root, "hashes", "--write"]) == 0
    assert sha(base / "tesseract.exe").upper() in capsys.readouterr().out
    assert bundle_files.main([*root, "check", "--require-tesseract"]) == 0
    shutil.rmtree(tmp_path / "third_party")
    assert bundle_files.main([*root, "hashes"]) == 1


# --- Avisos de terceros e instalador ------------------------------------------------------------


def test_notices_are_bundled_at_the_application_root(tmp_path: Path) -> None:
    (tmp_path / "packaging").mkdir()
    (tmp_path / "packaging" / "THIRD_PARTY_NOTICES.txt").write_text("avisos", encoding="utf-8")
    destinations = {str(rel) for _, rel in bundle_files.resource_files(tmp_path)}
    assert "THIRD_PARTY_NOTICES.txt" in destinations
    assert (ROOT / bundle_files.NOTICES_FILE).is_file()
    assert "THIRD_PARTY_NOTICES.txt" in {str(rel) for _, rel in bundle_files.resource_files(ROOT)}


def test_notices_mention_ocr_components_and_licenses_folder() -> None:
    raw = (ROOT / bundle_files.NOTICES_FILE).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # Inno Setup lee los .txt como UTF-8 con BOM
    content = raw.decode("utf-8-sig")
    for expected in ("Tesseract", "tessdata_fast 4.1.0", r"third_party\tesseract\licenses", "PySide6", "PyMuPDF"):
        assert expected in content


def test_installer_shows_and_installs_the_versioned_notices() -> None:
    content = ISS.read_text(encoding="utf-8-sig")
    assert '#define NoticesFile "..\\THIRD_PARTY_NOTICES.txt"' in content
    assert "InfoAfterFile={#NoticesFile}" in content
    assert 'Source: "{#NoticesFile}"; DestDir: "{app}"' in content
    # Sale de packaging/ (versionado), nunca de third_party/tesseract/licenses: no rompe sin OCR.
    assert (ISS.parent / "..\\THIRD_PARTY_NOTICES.txt").resolve().is_file()
    assert "third_party\\tesseract\\licenses" not in content.split("[Files]")[1]


# --- Git y script de preparación ------------------------------------------------------------------


def test_gitignore_excludes_portable_tesseract_but_not_readme_or_manifest() -> None:
    if shutil.which("git") is None:
        pytest.skip("git no está disponible")

    def ignored(path: str) -> bool:
        result = subprocess.run(
            ["git", "check-ignore", "-q", path], cwd=ROOT, capture_output=True, check=False
        )
        return result.returncode == 0

    assert ignored("third_party/tesseract/tesseract.exe")
    assert ignored("third_party/tesseract/tessdata/spa.traineddata")
    assert not ignored("third_party/README.md")
    assert not ignored("third_party/tesseract.sha256.json")


def test_prepare_script_is_offline_and_supports_installer_and_folder() -> None:
    content = PREPARE.read_text(encoding="utf-8-sig")
    for forbidden in ("Invoke-WebRequest", "Invoke-RestMethod", "Start-BitsTransfer", "WebClient", "curl ", "wget "):
        assert forbidden not in content, forbidden
    for expected in (
        "$InstallerPath",
        "$SourceDir",
        "$SpaPath",
        "$EngPath",
        "$LicensesDir",
        "7z.exe",
        "check --require-tesseract",
        "Get-FileHash -Algorithm SHA256",
        "-Force",
    ):
        assert expected in content, expected


def test_readme_documents_origin_structure_and_no_invented_hashes() -> None:
    readme = (ROOT / "third_party" / "README.md").read_text(encoding="utf-8")
    for expected in (
        "UB-Mannheim/tesseract",
        "tessdata_fast/releases/tag/4.1.0",
        "configs/tsv",
        "licenses/",
        "prepare_tesseract.ps1",
        "check --require-tesseract",
        "Get-FileHash",
        "no se sube a Git",
    ):
        assert expected in readme, expected
    assert not re.search(r"\b[0-9A-Fa-f]{64}\b", readme)  # ningún hash escrito a mano

# --- Hashes obligatorios en publicación y paquete compilado ---------------------------------------


def test_manifest_covers_the_binary_every_dll_and_both_languages(tmp_path: Path) -> None:
    make_tesseract(tmp_path)
    assert bundle_files.manifest_keys(tmp_path) == [
        "tesseract.exe",
        "libleptonica-6.dll",
        "libtesseract-5.dll",
        "tessdata/spa.traineddata",
        "tessdata/eng.traineddata",
    ]
    hashes = bundle_files.write_manifest(tmp_path)
    assert set(hashes) == set(bundle_files.manifest_keys(tmp_path))
    assert "tessdata/osd.traineddata" not in hashes  # solo se distribuyen spa y eng


def test_release_fails_when_one_hash_is_empty_or_one_file_is_altered(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path)
    hashes = bundle_files.write_manifest(tmp_path)
    assert bundle_files.release_problems(tmp_path) == []
    write_manifest(tmp_path, {**hashes, "libtesseract-5.dll": ""})
    [problem] = bundle_files.release_problems(tmp_path)
    assert "libtesseract-5.dll" in problem and "no tiene SHA-256" in problem
    write_manifest(tmp_path, hashes)
    (base / "libleptonica-6.dll").write_bytes(b"dll alterada")
    [problem] = bundle_files.release_problems(tmp_path)
    assert "no coincide" in problem and "libleptonica-6.dll" in problem


def test_release_fails_for_a_dll_added_after_the_manifest_was_written(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path)
    bundle_files.write_manifest(tmp_path)
    (base / "libnueva-1.dll").write_bytes(b"dll nueva")
    [problem] = bundle_files.release_problems(tmp_path)
    assert "libnueva-1.dll" in problem


def test_write_manifest_drops_hashes_of_files_that_no_longer_exist(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path)
    bundle_files.write_manifest(tmp_path)
    (base / "libleptonica-6.dll").unlink()
    assert "libleptonica-6.dll" not in bundle_files.write_manifest(tmp_path)


def make_dist(tmp_path: Path, layout: str = "pyinstaller") -> Path:
    """Paquete compilado de prueba con la copia de Tesseract donde la deja cada empaquetador."""
    make_tesseract(tmp_path / "repo")
    bundle_files.write_manifest(tmp_path / "repo")
    dist = tmp_path / "dist" / "FolioPDF"
    inside = dist / "_internal" / "third_party" / "tesseract" if layout == "pyinstaller" else dist / "third_party" / "tesseract"
    for path, relative in bundle_files.tesseract_files(tmp_path / "repo"):
        target = inside / relative.relative_to(Path("third_party") / "tesseract")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return dist


@pytest.mark.parametrize("layout", ["pyinstaller", "nuitka"])
def test_dist_copy_matching_the_manifest_passes(tmp_path: Path, layout: str) -> None:
    dist = make_dist(tmp_path, layout)
    assert bundle_files.dist_problems(dist, tmp_path / "repo") == []


def test_dist_with_an_altered_or_extra_binary_is_reported(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    inside = dist / "_internal" / "third_party" / "tesseract"
    (inside / "libtesseract-5.dll").write_bytes(b"alterada en el paquete")
    (inside / "intruso.exe").write_bytes(b"MZ")
    problems = bundle_files.dist_problems(dist, tmp_path / "repo")
    assert any("libtesseract-5.dll" in p and "no coincide" in p for p in problems)
    assert any("intruso.exe" in p and "no figura" in p for p in problems)


def test_dist_missing_a_file_or_with_an_empty_manifest_hash_is_reported(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    inside = dist / "_internal" / "third_party" / "tesseract"
    (inside / "libleptonica-6.dll").unlink()
    assert any("libleptonica-6.dll" in p for p in bundle_files.dist_problems(dist, tmp_path / "repo"))
    (inside / "libleptonica-6.dll").write_bytes(b"dll")
    manifest = bundle_files.load_manifest(tmp_path / "repo")
    write_manifest(tmp_path / "repo", {**manifest, "tessdata/eng.traineddata": ""})
    assert any("eng.traineddata" in p and "no tiene SHA-256" in p for p in bundle_files.dist_problems(dist, tmp_path / "repo"))
    # Sin exigir, un hash vacío en el manifiesto no es un error del paquete.
    assert not any("eng.traineddata" in p for p in bundle_files.dist_problems(dist, tmp_path / "repo", require=False))


def test_dist_without_tesseract_is_only_an_error_when_required(tmp_path: Path) -> None:
    dist = tmp_path / "dist" / "FolioPDF"
    dist.mkdir(parents=True)
    assert bundle_files.dist_problems(dist, tmp_path, require=False) == []
    [problem] = bundle_files.dist_problems(dist, tmp_path, require=True)
    assert "no incluye" in problem


def test_verify_dist_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    dist = make_dist(tmp_path)
    root = ["--root", str(tmp_path / "repo")]
    assert bundle_files.main([*root, "verify-dist", str(dist), "--require-tesseract"]) == 0
    assert "coincide" in capsys.readouterr().out
    (dist / "_internal" / "third_party" / "tesseract" / "tesseract.exe").write_bytes(b"MZ distinto")
    assert bundle_files.main([*root, "verify-dist", str(dist)]) == 1
    assert "ERROR: paquete" in capsys.readouterr().out
    assert bundle_files.main([*root, "verify-dist", str(tmp_path / "no existe")]) == 1


def test_build_scripts_verify_the_packaged_copy() -> None:
    for name in ("build_pyinstaller.ps1", "build_nuitka.ps1", "build_installer.ps1"):
        content = (ROOT / "scripts" / name).read_text(encoding="utf-8-sig")
        assert "verify-dist" in content, name
    assert "$RequireTesseract" in (ROOT / "scripts" / "build_installer.ps1").read_text(encoding="utf-8-sig")


def test_installer_removes_local_data_but_keeps_the_user_configuration() -> None:
    content = ISS.read_text(encoding="utf-8-sig")
    section = content.split("[UninstallDelete]")[1].split("[Run]")[0]
    for expected in ("\\tmp", "\\logs", "temp_journal.json*", "instance-*.lock", "dirifempty"):
        assert expected in section, expected
    assert "{userappdata}" not in content and "%APPDATA%\\FolioPDF" not in section  # config intacta


@pytest.mark.parametrize(
    ("path", "ignored"),
    [
        ("documento personal.pdf", True),
        ("informe.docx", True),
        ("foliopdf.log", True),
        (".env", True),
        ("certificado.pfx", True),
        ("config.json", True),
        (".kiro/steering/product.md", True),
        (".vscode/settings.json", True),
        ("src/ui/app.py", False),
        ("third_party/tesseract.sha256.json", False),
        ("packaging/THIRD_PARTY_NOTICES.txt", False),
    ],
)
def test_gitignore_keeps_personal_files_and_tools_out(path: str, ignored: bool) -> None:
    if shutil.which("git") is None:
        pytest.skip("git no está disponible")
    result = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", path], cwd=ROOT, capture_output=True, check=False
    )
    assert (result.returncode == 0) is ignored
