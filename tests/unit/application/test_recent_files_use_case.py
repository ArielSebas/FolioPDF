from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from application.ports.file_store import FileStorePort, InputFileStat
from application.use_cases.recent_files import RecentFiles


class MemoryPort:
    def __init__(self, initial: Sequence[str] = ()) -> None:
        self.stored: tuple[str, ...] = tuple(initial)

    def load(self) -> tuple[str, ...]:
        return self.stored

    def save(self, entries: Sequence[str]) -> None:
        self.stored = tuple(entries)


class DiskStats:
    def exists(self, path: Path) -> bool:
        return path.exists()

    def stat_input(self, path: Path) -> InputFileStat:
        is_file = path.is_file()
        return InputFileStat(path.exists(), is_file, is_file, 0)


def make(port: MemoryPort) -> RecentFiles:
    files: FileStorePort = DiskStats()  # type: ignore[assignment]
    return RecentFiles(port, files)


def test_record_list_remove_and_clear() -> None:
    port = MemoryPort()
    recent = make(port)
    recent.record_opened(Path(r"C:\a.pdf"))
    recent.record_opened(Path(r"C:\b.pdf"))
    assert recent.list_recent() == (Path(r"C:\b.pdf"), Path(r"C:\a.pdf"))
    assert recent.remove(Path(r"c:\B.PDF")) == (Path(r"C:\a.pdf"),)
    assert port.stored == (r"C:\a.pdf",)
    recent.clear()
    assert recent.list_recent() == ()
    assert port.stored == ()


def test_record_deduplicates() -> None:
    recent = make(MemoryPort())
    recent.record_opened(Path(r"C:\a.pdf"))
    recent.record_opened(Path(r"C:\b.pdf"))
    assert recent.record_opened(Path(r"c:\A.pdf"))[0] == Path(r"c:\A.pdf")
    assert len(recent.list_recent()) == 2


def test_is_available_checks_the_disk(tmp_path: Path) -> None:
    present = tmp_path / "a.pdf"
    present.write_bytes(b"%PDF-")
    recent = make(MemoryPort())
    assert recent.is_available(present)
    assert not recent.is_available(tmp_path / "no_existe.pdf")
    assert not recent.is_available(tmp_path)
