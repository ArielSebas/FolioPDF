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
    assert bundle_files.tesseract_problems(tmp_path) == []
    assert bundle_files.release_problems(tmp_path) == []


def test_release_requires_a_non_empty_licenses_folder(tmp_path: Path) -> None:
    base = make_tesseract(tmp_path, licenses=False)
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


def test_empty_manifest_means_unverified_not_an_error(tmp_path: Path) -> None:
    make_tesseract(tmp_path)
    write_manifest(tmp_path, {key: "" for key in bundle_files.MANIFEST_KEYS})
    assert bundle_files.tesseract_problems(tmp_path) == []
    assert bundle_files.unverified_files(tmp_path) == list(bundle_files.MANIFEST_KEYS)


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


def test_repository_manifest_has_no_invented_hashes() -> None:
    """El manifiesto versionado empieza vacío: se rellena con los archivos reales del equipo."""
    hashes = bundle_files.load_manifest(ROOT)
    assert set(hashes) == set(bundle_files.MANIFEST_KEYS)
    if not (ROOT / "third_party" / "tesseract" / "tesseract.exe").is_file():
        assert all(value == "" for value in hashes.values())


# --- Línea de órdenes ------------------------------------------------------------------------


def test_check_and_hashes_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = make_tesseract(tmp_path, licenses=False)
    root = ["--root", str(tmp_path)]
    assert bundle_files.main([*root, "check"]) == 0
    out = capsys.readouterr().out
    assert "completo" in out and "licenses" in out  # en desarrollo solo avisa
    assert bundle_files.main([*root, "check", "--require-tesseract"]) == 1
    assert "ERROR" in capsys.readouterr().out
    (base / "licenses").mkdir()
    (base / "licenses" / "LICENSE").write_text("texto", encoding="utf-8")
    assert bundle_files.main([*root, "check", "--require-tesseract"]) == 0
    assert bundle_files.main([*root, "hashes"]) == 0
    assert sha(base / "tesseract.exe").upper() in capsys.readouterr().out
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
