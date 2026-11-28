from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.ports.file_search import FileSearchLimits
from application.ports.file_store import FileStorePort
from application.use_cases.find_moved_file import FindMovedFile
from application.use_cases.recent_files import RecentFiles
from tests.unit.application.test_recent_files_use_case import DiskStats, MemoryPort

PARENT = Path("C:\\Docs\\Viejo")


class FakeSearch:
    def __init__(self, found: Sequence[Path] = (), error: Exception | None = None) -> None:
        self.found = tuple(found)
        self.error = error
        self.calls: list[tuple[str, list[Path], FileSearchLimits]] = []

    def find_by_name(
        self, file_name: str, roots: Sequence[Path], limits: FileSearchLimits, token: CancellationToken
    ) -> tuple[Path, ...]:
        self.calls.append((file_name, list(roots), limits))
        if self.error is not None:
            raise self.error
        return self.found


class FakeFolders:
    def search_roots(self) -> tuple[Path, ...]:
        return (Path("C:\\U\\Desktop"), Path("C:\\U\\Documents"), Path("c:\\u\\DOCUMENTS"))


class FakeFiles:
    def __init__(self, existing: set[Path], pdfs: set[Path]) -> None:
        self.existing = existing
        self.pdfs = pdfs

    def exists(self, path: Path) -> bool:
        return path in self.existing

    def read_header(self, path: Path, n: int) -> bytes:
        if path not in self.pdfs:
            raise OSError("no legible")
        return b"%PDF-1.7"[:n] if path != Path("C:\\U\\Desktop\\informe.pdf") else b"<html>"[:n]


def make(search: FakeSearch, parent_exists: bool) -> FindMovedFile:
    files: FileStorePort = FakeFiles(  # type: ignore[assignment]
        {PARENT} if parent_exists else set(),
        {Path("C:\\U\\Documents\\informe.pdf"), Path("C:\\U\\Desktop\\informe.pdf")},
    )
    return FindMovedFile(search, FakeFolders(), files)


def test_searches_original_folder_first_then_user_folders_without_duplicates() -> None:
    search = FakeSearch()
    make(search, parent_exists=True).execute(PARENT / "informe.pdf", ThreadingCancellationToken())
    name, roots, limits = search.calls[0]
    assert name == "informe.pdf"
    assert roots == [PARENT, Path("C:\\U\\Desktop"), Path("C:\\U\\Documents")]
    assert (limits.max_depth, limits.max_seconds) == (3, 2.0)
    assert limits.max_folders > 0


def test_original_folder_is_skipped_when_it_no_longer_exists() -> None:
    search = FakeSearch()
    make(search, parent_exists=False).execute(PARENT / "informe.pdf", ThreadingCancellationToken())
    assert search.calls[0][1] == [Path("C:\\U\\Desktop"), Path("C:\\U\\Documents")]


def test_only_candidates_with_a_real_pdf_header_are_returned() -> None:
    good = Path("C:\\U\\Documents\\informe.pdf")
    fake_pdf = Path("C:\\U\\Desktop\\informe.pdf")  # cabecera de otro formato
    unreadable = Path("C:\\U\\Otro\\informe.pdf")
    search = FakeSearch([fake_pdf, good, unreadable])
    result = make(search, True).execute(PARENT / "informe.pdf", ThreadingCancellationToken())
    assert result == (good,)


def test_search_errors_and_invalid_paths_give_no_results() -> None:
    boom = FakeSearch(error=RuntimeError("fallo"))
    assert make(boom, True).execute(PARENT / "informe.pdf", ThreadingCancellationToken()) == ()
    idle = FakeSearch([Path("C:\\x\\informe.pdf")])
    assert make(idle, True).execute(Path("relativo.pdf"), ThreadingCancellationToken()) == ()
    assert idle.calls == []


def test_replace_swaps_old_for_new_at_the_front(tmp_path: Path) -> None:
    port = MemoryPort([r"C:\a.pdf", r"C:\viejo\x.pdf", r"C:\b.pdf"])
    recent = RecentFiles(port, DiskStats())  # type: ignore[arg-type]
    result = recent.replace(Path(r"c:\VIEJO\x.pdf"), Path(r"C:\nuevo\x.pdf"))
    assert result == (Path(r"C:\nuevo\x.pdf"), Path(r"C:\a.pdf"), Path(r"C:\b.pdf"))
    assert port.stored == (r"C:\nuevo\x.pdf", r"C:\a.pdf", r"C:\b.pdf")


def test_nearest_existing_folder(tmp_path: Path) -> None:
    recent = RecentFiles(MemoryPort(), DiskStats())  # type: ignore[arg-type]
    assert recent.nearest_existing_folder(tmp_path / "a" / "b" / "x.pdf") == tmp_path
    assert recent.nearest_existing_folder(tmp_path / "x.pdf") == tmp_path
