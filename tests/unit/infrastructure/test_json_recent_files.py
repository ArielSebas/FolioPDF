from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from application.use_cases.recent_files import RecentFiles
from domain.config import AppConfig
from infrastructure.files.atomic_file_store import AtomicFileStore
from infrastructure.files.json_recent_files import MAX_RECENT_FILE_BYTES, JsonRecentFilesStore
from infrastructure.system.clock import SystemClock, SystemSleeper


def make_store(tmp_path: Path) -> tuple[JsonRecentFilesStore, Path, AtomicFileStore]:
    files = AtomicFileStore(
        AppConfig(), SystemClock(), SystemSleeper(),
        journal_path=tmp_path / "journal.json", tmp_dir=tmp_path / "tmp",
    )  # fmt: skip
    path = tmp_path / "datos" / "recent_files.json"
    return JsonRecentFilesStore(path, files), path, files


def test_missing_file_gives_empty_list(tmp_path: Path) -> None:
    store, _path, _files = make_store(tmp_path)
    assert store.load() == ()


def test_round_trip_creates_folder_and_leaves_no_temporaries(tmp_path: Path) -> None:
    store, path, _files = make_store(tmp_path)
    store.save([r"C:\a.pdf", r"C:\ñandú\b.pdf"])
    assert store.load() == (r"C:\a.pdf", r"C:\ñandú\b.pdf")
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1
    assert [p.name for p in path.parent.iterdir()] == ["recent_files.json"]


def test_corrupt_variants_give_empty_list(tmp_path: Path) -> None:
    store, path, _files = make_store(tmp_path)
    path.parent.mkdir(parents=True)
    good = json.dumps({"version": 1, "files": [r"C:\a.pdf"]}).encode()
    for content in (
        b"", b"   ", good[:-7], b"\xff\xfe\x00basura", b"[]", b'{"files": 3}', b"null",
        b'{"files": [1, null, "x.txt"]}', b"x" * (MAX_RECENT_FILE_BYTES + 1),
    ):  # fmt: skip
        path.write_bytes(content)
        assert store.load() == (), content[:20]


def test_directory_in_place_of_file_does_not_raise(tmp_path: Path) -> None:
    store, path, _files = make_store(tmp_path)
    path.mkdir(parents=True)
    assert store.load() == ()
    store.save([r"C:\a.pdf"])  # no puede escribir: no lanza


def test_failed_write_keeps_previous_content(tmp_path: Path) -> None:
    store, path, files = make_store(tmp_path)
    store.save([r"C:\a.pdf"])

    def boom(*_args: object, **_kwargs: object) -> object:
        raise OSError("disco lleno")

    files.begin_write = boom  # type: ignore[method-assign]
    store.save([r"C:\b.pdf"])
    assert store.load() == (r"C:\a.pdf",)


def test_recovers_from_corruption_and_overwrites(tmp_path: Path) -> None:
    store, path, files = make_store(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{truncado", encoding="utf-8")
    recent = RecentFiles(store, files)
    recent.record_opened(Path(r"C:\a.pdf"))
    assert recent.list_recent() == (Path(r"C:\a.pdf"),)


def test_logs_do_not_contain_paths(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    store, path, _files = make_store(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{roto", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="foliopdf.recent"):
        assert store.load() == ()
    assert caplog.records
    assert str(tmp_path) not in caplog.text
