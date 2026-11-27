"""Licencia, autoría y versión coherentes entre pyproject, ejecutables, instalador y avisos."""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

import pytest

from domain.project_links import COPYRIGHT_LINE, ISSUES_URL, REPOSITORY_URL
from folio_app import __version__

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packaging"))
import bundle_files  # noqa: E402

AUTHOR = "Ariel Sebastian Cuenca Paillacho"


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8-sig")


def test_license_is_the_official_agpl_text_without_prepended_lines() -> None:
    data = (ROOT / "LICENSE").read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data
    text = data.decode("utf-8")
    assert text.lstrip().startswith("GNU AFFERO GENERAL PUBLIC LICENSE")
    assert "Version 3, 19 November 2007" in text
    assert "Copyright (C) 2007 Free Software Foundation, Inc." in text
    assert AUTHOR not in text  # el copyright del autor va en los demás archivos
    assert text.rstrip().endswith("<https://www.gnu.org/licenses/>.")
    assert len(text) > 33_000  # texto completo, no un resumen


def test_pyproject_declares_author_license_and_urls_and_matches_the_app_version() -> None:
    project = tomllib.loads(read("pyproject.toml"))["project"]
    assert project["version"] == __version__
    assert project["license"] == "AGPL-3.0-only"
    assert project["license-files"] == ["LICENSE"]
    assert project["authors"] == [{"name": AUTHOR}]
    assert project["urls"]["Repository"] == REPOSITORY_URL
    assert project["urls"]["Issues"] == ISSUES_URL
    assert COPYRIGHT_LINE in read("pyproject.toml")


@pytest.mark.parametrize(
    ("file", "exe"),
    [("version_info_gui.txt", "FolioPDF.exe"), ("version_info_cli.txt", "FolioPDF-cli.exe")],
)
def test_windows_version_resources_carry_author_and_version(file: str, exe: str) -> None:
    path = ROOT / "packaging" / "pyinstaller" / file
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")
    text = path.read_text(encoding="utf-8")
    assert COPYRIGHT_LINE in text
    assert f'StringStruct("CompanyName", "{AUTHOR}")' in text
    assert f'StringStruct("OriginalFilename", "{exe}")' in text
    assert f'StringStruct("ProductVersion", "{__version__}.0")' in text
    assert f'StringStruct("FileVersion", "{__version__}.0")' in text
    assert REPOSITORY_URL in text
    major, minor, patch = (int(part) for part in __version__.split("."))
    assert f"filevers=({major}, {minor}, {patch}, 0)" in text


def test_spec_links_both_version_resources() -> None:
    spec = read("packaging/pyinstaller/folio.spec")
    assert spec.count("version=VERSION_GUI") == 1 and spec.count("version=VERSION_CLI") == 1
    assert COPYRIGHT_LINE in spec


def test_installer_has_publisher_urls_license_and_bom() -> None:
    path = ROOT / "packaging" / "installer" / "folio.iss"
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")  # Inno Setup necesita BOM para las tildes
    text = path.read_text(encoding="utf-8-sig")
    assert COPYRIGHT_LINE in text
    assert f'#define Publisher "{AUTHOR}"' in text
    assert f'#define RepoUrl "{REPOSITORY_URL}"' in text
    for line in (
        "AppPublisher={#Publisher}",
        "AppPublisherURL={#RepoUrl}",
        "AppSupportURL={#RepoUrl}/issues",
        "AppUpdatesURL={#RepoUrl}/releases",
    ):
        assert line in text
    assert 'Source: "{#LicenseFile}"; DestDir: "{app}"' in text
    assert 'Source: "{#NoticesFile}"; DestDir: "{app}"' in text
    default = re.search(r'#define AppVersion "([^"]+)"', text)
    assert default is not None and default.group(1) == __version__


def test_notices_have_copyright_agpl_and_every_runtime_dependency() -> None:
    text = read("packaging/THIRD_PARTY_NOTICES.txt")
    assert COPYRIGHT_LINE in text and "AGPL-3.0" in text and "LICENSE" in text
    dependencies = tomllib.loads(read("pyproject.toml"))["project"]["dependencies"]
    for dependency in dependencies:
        name = re.split(r"[<>=!~\[ ]", dependency, maxsplit=1)[0]
        assert name.lower() in text.lower(), name
    assert "pdf2docx 0.5.13: MIT" in text and "python-docx 1.2.0: MIT" in text
    assert "Tesseract" in text


def test_license_and_notices_are_part_of_the_bundle() -> None:
    destinations = {relative.as_posix() for _source, relative in bundle_files.resource_files(ROOT)}
    assert {"LICENSE", "THIRD_PARTY_NOTICES.txt"} <= destinations


def test_issue_templates_are_in_spanish_and_warn_about_personal_pdfs() -> None:
    folder = ROOT / ".github" / "ISSUE_TEMPLATE"
    for name in ("bug_report.md", "feature_request.md"):
        text = (folder / name).read_text(encoding="utf-8")
        assert text.startswith("---\n") and "name:" in text and "about:" in text
        assert "PDF" in text and "datos personales" in text
        assert "\r" not in text


def test_icon_files_are_valid_and_travel_in_the_bundle() -> None:
    from PIL import Image

    ico = ROOT / "src" / "ui" / "resources" / "FolioPDF.ico"
    png = ROOT / "src" / "ui" / "resources" / "FolioPDF.png"
    with Image.open(ico) as icon:
        assert icon.format == "ICO" and {(16, 16), (32, 32), (256, 256)} <= set(icon.info["sizes"])
    with Image.open(png) as logo:
        assert logo.width == logo.height >= 256
    destinations = {relative.as_posix() for _source, relative in bundle_files.resource_files(ROOT)}
    assert {"ui/resources/FolioPDF.ico", "ui/resources/FolioPDF.png"} <= destinations
    assert '"resources/*.ico"' in read("pyproject.toml")


def test_spec_and_installer_use_the_official_icon() -> None:
    spec = read("packaging/pyinstaller/folio.spec")
    assert 'FolioPDF.ico"' in spec and spec.count("icon=ICON") == 2  # GUI y CLI
    iss = read("packaging/installer/folio.iss")
    assert '#define IconFile "..\\..\\src\\ui\\resources\\FolioPDF.ico"' in iss
    assert "SetupIconFile={#IconFile}" in iss
    assert "UninstallDisplayIcon={app}\\{#AppExe},0\n" in iss
    assert iss.count('IconFilename: "{app}\\{#AppExe}"') == 2  # menú Inicio y escritorio
    assert (ROOT / "packaging" / "installer" / "..\\..\\src\\ui\\resources\\FolioPDF.ico").is_file()