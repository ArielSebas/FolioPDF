"""Apertura segura de resultados y del Explorador (hallazgos de la auditoría)."""
from __future__ import annotations

import ntpath
import os
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from pytestqt.qtbot import QtBot

from ui import strings_es
from ui.adapters.qt_shell_opener import (
    EXPLORER,
    OPENABLE_SUFFIXES,
    BlockedFileTypeError,
    QtShellOpener,
    explorer_path,
)
from ui.widgets.confirmation_panel import ConfirmationPanel

ALLOWED = ["informe.pdf", "Informe final.PDF", "carta.docx", "Carta.DOCX", "pagina_001.png", "foto.jpg", "foto.JPEG"]
BLOCKED = [
    "x.bat",
    "x.cmd",
    "x.exe",
    "x.lnk",
    "x.ps1",
    "x.vbs",
    "x.js",
    "x.wsf",
    "x.scr",
    "x.com",
    "x.msi",
    "x.jar",
    "x.url",
    "x.hta",
    "x.reg",
    "x.dll",
    "x.docm",
    "x.pdf.bat",
    "x.pdf.lnk",
    "sin_extension",
    "x.txt",
    "x.BAT",
]


class _Launcher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def __call__(self, program: str, native_arguments: str) -> bool:
        self.calls.append((program, native_arguments))
        return True


class _UrlOpener:
    def __init__(self) -> None:
        self.urls: list[QUrl] = []

    def __call__(self, url: QUrl) -> bool:
        self.urls.append(url)
        return True


def _opener() -> tuple[QtShellOpener, _Launcher, _UrlOpener]:
    launcher, urls = _Launcher(), _UrlOpener()
    return QtShellOpener(launcher=launcher, url_opener=urls), launcher, urls


# --- Explorador con ruta completa --------------------------------------------------------------


def test_explorer_is_launched_by_its_full_windows_path(tmp_path: Path) -> None:
    assert ntpath.isabs(EXPLORER) and ntpath.basename(EXPLORER).lower() == "explorer.exe"
    root = os.environ.get("SystemRoot") or os.environ.get("windir")
    assert root is not None and ntpath.normcase(ntpath.dirname(EXPLORER)) == ntpath.normcase(root)
    target = tmp_path / "x.pdf"
    target.write_bytes(b"%PDF-")
    opener, launcher, _ = _opener()
    opener.reveal_in_folder(target)
    [(program, _arguments)] = launcher.calls
    assert ntpath.isabs(program) and program == EXPLORER  # nunca "explorer.exe" a secas


def test_explorer_path_ignores_the_current_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "explorer.exe").write_bytes(b"MZ falso")
    assert not explorer_path().startswith(str(tmp_path))


def test_explorer_path_uses_the_windows_folder_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SystemRoot", r"D:\Windows")
    assert explorer_path() == r"D:\Windows\explorer.exe"


# --- open_path: solo lo que FolioPDF genera ------------------------------------------------------


@pytest.mark.parametrize("name", ALLOWED)
def test_generated_file_types_open_with_the_default_app(tmp_path: Path, name: str) -> None:
    target = tmp_path / name
    target.write_bytes(b"contenido")
    opener, _launcher, urls = _opener()
    opener.open_path(target)
    assert len(urls.urls) == 1


@pytest.mark.parametrize("name", BLOCKED)
def test_executable_and_unknown_types_are_never_opened(tmp_path: Path, name: str) -> None:
    target = tmp_path / name
    target.write_bytes(b"echo peligro")
    opener, launcher, urls = _opener()
    with pytest.raises(BlockedFileTypeError):
        opener.open_path(target)
    assert urls.urls == [] and launcher.calls == []


def test_folders_still_open_even_if_their_name_looks_like_a_file(tmp_path: Path) -> None:
    for name in ("PDF cortados (2)", "Imágenes – exportación ñ", "carpeta.bat"):
        folder = tmp_path / name
        folder.mkdir()
        opener, _launcher, urls = _opener()
        opener.open_path(folder)
        assert len(urls.urls) == 1


def test_revealing_a_blocked_file_only_selects_it_and_never_runs_it(tmp_path: Path) -> None:
    target = tmp_path / "x.bat"
    target.write_bytes(b"echo")
    opener, launcher, urls = _opener()
    opener.reveal_in_folder(target)  # solo abre el Explorador con el archivo seleccionado
    assert urls.urls == [] and len(launcher.calls) == 1


def test_the_allow_list_has_no_executable_types() -> None:
    assert OPENABLE_SUFFIXES == {".pdf", ".docx", ".png", ".jpg", ".jpeg"}


def test_blocked_error_is_an_oserror_so_existing_callers_keep_working() -> None:
    assert issubclass(BlockedFileTypeError, OSError)


def test_confirmation_panel_explains_instead_of_opening_a_blocked_file(qtbot: QtBot, tmp_path: Path) -> None:
    target = tmp_path / "salida.bat"
    target.write_bytes(b"echo")
    opener, _launcher, urls = _opener()
    panel = ConfirmationPanel(opener)
    qtbot.addWidget(panel)
    panel.show_result([target])
    assert panel.open_file() is False
    assert panel.message_label.text() == strings_es.Confirmation.CANNOT_OPEN
    assert urls.urls == []


@pytest.mark.parametrize("name", ["resultado.pdf", "resultado.docx", "imagen_001.png", "imagen_001.jpg"])
def test_confirmation_panel_opens_every_kind_of_output_it_produces(qtbot: QtBot, tmp_path: Path, name: str) -> None:
    target = tmp_path / name
    target.write_bytes(b"contenido")
    opener, _launcher, urls = _opener()
    panel = ConfirmationPanel(opener)
    qtbot.addWidget(panel)
    panel.show_result([target])
    assert panel.open_file() is True
    assert len(urls.urls) == 1 and panel.message_label.text() == ""