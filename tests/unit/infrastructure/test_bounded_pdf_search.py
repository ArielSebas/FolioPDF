from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.ports.file_search import FileSearchLimits
from infrastructure.files import bounded_pdf_search
from infrastructure.files.bounded_pdf_search import BoundedPdfSearch
from infrastructure.system.user_folders import WindowsUserFolders


class FakeClock:
    def __init__(self, step: float = 0.0) -> None:
        self.now = 0.0
        self.step = step

    def monotonic(self) -> float:
        self.now += self.step
        return self.now


def touch(path: Path, content: bytes = b"%PDF-1.4") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def search(
    roots: list[Path],
    name: str = "informe.pdf",
    limits: FileSearchLimits | None = None,
    clock: FakeClock | None = None,
    token: ThreadingCancellationToken | None = None,
) -> tuple[Path, ...]:
    engine = BoundedPdfSearch(clock or FakeClock())
    return engine.find_by_name(
        name, roots, limits or FileSearchLimits(), token or ThreadingCancellationToken()
    )


def test_finds_case_insensitively_down_to_depth_three_only(tmp_path: Path) -> None:
    at_three = touch(tmp_path / "a" / "b" / "c" / "INFORME.PDF")
    touch(tmp_path / "a" / "b" / "c" / "d" / "informe.pdf")  # nivel 4: fuera del límite
    assert search([tmp_path], "Informe.pdf") == (at_three,)


def test_finds_in_the_root_itself_and_lists_nearest_first(tmp_path: Path) -> None:
    deep = touch(tmp_path / "x" / "y" / "informe.pdf")
    top = touch(tmp_path / "informe.pdf")
    assert search([tmp_path]) == (top, deep)


def test_only_real_pdf_files_match(tmp_path: Path) -> None:
    (tmp_path / "informe.pdf").mkdir()  # una carpeta con ese nombre no cuenta
    touch(tmp_path / "informe.pdf.txt")
    assert search([tmp_path]) == ()
    assert search([tmp_path], "informe.txt") == ()  # solo se buscan nombres .pdf


def test_expired_time_limit_stops_the_search(tmp_path: Path) -> None:
    touch(tmp_path / "informe.pdf")
    assert search([tmp_path], limits=FileSearchLimits(max_seconds=0.0)) == ()
    ticking = FakeClock(step=1.0)  # cada consulta del reloj "pasa" un segundo
    assert search([tmp_path], limits=FileSearchLimits(max_seconds=2.0), clock=ticking) == ()


def test_folder_limit_stops_the_search(tmp_path: Path) -> None:
    top = touch(tmp_path / "informe.pdf")
    touch(tmp_path / "sub" / "informe.pdf")
    assert search([tmp_path], limits=FileSearchLimits(max_folders=1)) == (top,)


def test_result_limit(tmp_path: Path) -> None:
    for number in range(5):
        touch(tmp_path / f"c{number}" / "informe.pdf")
    assert len(search([tmp_path], limits=FileSearchLimits(max_results=2))) == 2


def test_cancelled_token_returns_immediately(tmp_path: Path) -> None:
    touch(tmp_path / "informe.pdf")
    token = ThreadingCancellationToken()
    token.cancel()
    assert search([tmp_path], token=token) == ()


def test_permission_errors_are_ignored_silently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocked = tmp_path / "bloqueada"
    touch(blocked / "informe.pdf")
    reachable = touch(tmp_path / "libre" / "informe.pdf")
    real_scandir = os.scandir

    def scandir(path: str | Path) -> object:
        if Path(path) == blocked:
            raise PermissionError("sin acceso")
        return real_scandir(path)

    monkeypatch.setattr(bounded_pdf_search.os, "scandir", scandir)
    assert search([tmp_path]) == (reachable,)
    assert search([blocked, tmp_path / "no_existe"]) == ()  # raíz ilegible o inexistente


def test_repeated_and_overlapping_roots_do_not_duplicate_results(tmp_path: Path) -> None:
    found = touch(tmp_path / "sub" / "informe.pdf")
    assert search([tmp_path, tmp_path, tmp_path / "sub"]) == (found,)


def test_symlink_loops_are_not_followed(tmp_path: Path) -> None:
    found = touch(tmp_path / "real" / "informe.pdf")
    try:
        os.symlink(tmp_path, tmp_path / "real" / "bucle", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("no se pueden crear enlaces simbólicos sin privilegios")
    assert search([tmp_path]) == (found,)


def test_search_does_not_log_paths(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    touch(tmp_path / "secreto_personal" / "informe.pdf")
    with caplog.at_level(logging.DEBUG):
        search([tmp_path])
    assert "secreto_personal" not in caplog.text
    assert str(tmp_path) not in caplog.text


def test_user_folders_returns_desktop_documents_and_downloads() -> None:
    roots = WindowsUserFolders().search_roots()
    assert len(roots) == 3
    assert all(isinstance(root, Path) and root.is_absolute() for root in roots)
