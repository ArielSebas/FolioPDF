"""Pruebas de integración de ``AtomicFileStore`` sobre el sistema de archivos real.

Todas usan una carpeta con espacios, tildes y ``ñ`` bajo ``tmp_path``.
"""
from __future__ import annotations

import errno
import json
import sys
from pathlib import Path

import pytest

from application.ports.file_store import PendingWrite
from domain.config import AppConfig
from domain.errors import (
    DestinationLockedError,
    InputUnreadableError,
    InsufficientSpaceError,
    OperationCancelledError,
)
from infrastructure.files.atomic_file_store import AtomicFileStore, _DiskUsage
from infrastructure.process.subprocess_runner import SubprocessRunner
from infrastructure.system.clock import SystemClock, SystemSleeper
from infrastructure.system.url_opener import WindowsUrlOpener
from tests.support.fakes import CountdownToken, FakeClock, FakeSleeper

pytestmark = pytest.mark.integration

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="requiere semántica de Windows")


class _NeverCancelled:
    def is_cancelled(self) -> bool:
        return False

    def raise_if_cancelled(self) -> None:
        return None


class _TickingClock:
    """Cada lectura avanza ``step`` segundos."""

    def __init__(self, step: float) -> None:
        self._now = 0.0
        self._step = step

    def monotonic(self) -> float:
        self._now += self._step
        return self._now


@pytest.fixture
def work(tmp_path: Path) -> Path:
    folder = tmp_path / "Carpeta de prueba áéíóú ñandú"
    folder.mkdir()
    return folder


@pytest.fixture
def appdata(tmp_path: Path) -> Path:
    folder = tmp_path / "Datos de la app ñ"
    folder.mkdir()
    return folder


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def sleeper(clock: FakeClock) -> FakeSleeper:
    return FakeSleeper(clock)


def make_store(
    appdata: Path,
    clock: FakeClock,
    sleeper: FakeSleeper,
    *,
    free: int | None = None,
) -> AtomicFileStore:
    def usage(_: Path) -> _DiskUsage:
        return _DiskUsage(total=free or 0, used=0, free=free if free is not None else 10**15)

    return AtomicFileStore(
        AppConfig(),
        clock,
        sleeper,
        journal_path=appdata / "temp_journal.json",
        tmp_dir=appdata / "tmp",
        disk_usage=usage,
    )


def journal(appdata: Path) -> list[str]:
    path = appdata / "temp_journal.json"
    if not path.exists():
        return []
    data: list[str] = json.loads(path.read_text(encoding="utf-8"))
    return data


def leftovers(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name.startswith(".foliopdf-"))


def write(pending: PendingWrite, content: bytes) -> None:
    pending.temp_path.write_bytes(content)


# --- Éxito atómico -------------------------------------------------------------------------


def test_commit_creates_destination_and_leaves_no_temp(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    dest = work / "resultado final ñ.pdf"
    with store.begin_write(dest, 10) as pending:
        assert pending.temp_path.parent == dest.parent
        assert pending.temp_path.exists()
        write(pending, b"%PDF-contenido")
        assert pending.commit(_NeverCancelled()) == dest
    assert dest.read_bytes() == b"%PDF-contenido"
    assert [p.name for p in work.iterdir()] == [dest.name]
    assert journal(appdata) == []


def test_commit_replaces_existing_destination(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    dest = work / "existente.pdf"
    dest.write_bytes(b"viejo")
    with store.begin_write(dest, 10) as pending:
        write(pending, b"nuevo")
        pending.commit(_NeverCancelled())
    assert dest.read_bytes() == b"nuevo"
    assert leftovers(work) == []


def test_commit_to_writes_to_alternative_destination(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    original = work / "a.pdf"
    original.write_bytes(b"intacto")
    alternative = work / "a (1).pdf"
    with store.begin_write(original, 10) as pending:
        write(pending, b"otro")
        assert pending.commit_to(alternative, _NeverCancelled()) == alternative
    assert original.read_bytes() == b"intacto"
    assert alternative.read_bytes() == b"otro"
    assert leftovers(work) == []


def test_concurrent_temps_have_unique_names(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    dest = work / "mismo.pdf"
    pendings = [store.begin_write(dest, 1) for _ in range(5)]
    assert len({p.temp_path for p in pendings}) == 5
    for pending in pendings:
        pending.discard()
    assert leftovers(work) == []


def test_begin_write_dir_commits_folder(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    final = work / "Páginas divididas ñ"
    with store.begin_write_dir(final, 10) as pending:
        assert pending.temp_path.is_dir()
        (pending.temp_path / "parte 1.pdf").write_bytes(b"1")
        (pending.temp_path / "parte 2.pdf").write_bytes(b"2")
        pending.commit(_NeverCancelled())
    assert sorted(p.name for p in final.iterdir()) == ["parte 1.pdf", "parte 2.pdf"]
    assert leftovers(work) == []
    assert journal(appdata) == []


# --- Fallo y cancelación ---------------------------------------------------------------------


def test_error_inside_with_keeps_previous_destination_and_removes_temp(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    dest = work / "previo.pdf"
    dest.write_bytes(b"previo")
    with pytest.raises(RuntimeError):
        with store.begin_write(dest, 10) as pending:
            write(pending, b"a medias")
            raise RuntimeError("fallo de escritura")
    assert dest.read_bytes() == b"previo"
    assert leftovers(work) == []
    assert journal(appdata) == []


def test_cancellation_before_replace_keeps_destination_and_removes_temp(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    dest = work / "previo.pdf"
    dest.write_bytes(b"previo")
    with pytest.raises(OperationCancelledError):
        with store.begin_write(dest, 10) as pending:
            write(pending, b"nuevo")
            pending.commit(CountdownToken(0))
    assert dest.read_bytes() == b"previo"
    assert leftovers(work) == []


def test_discard_is_idempotent(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    pending = store.begin_write(work / "x.pdf", 1)
    pending.discard()
    pending.discard()
    assert leftovers(work) == []
    assert sleeper.sleeps == []


def test_insufficient_space_reports_required_bytes_and_creates_nothing(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper, free=100)
    with pytest.raises(InsufficientSpaceError) as info:
        store.begin_write(work / "grande.pdf", 5_000)
    assert info.value.needed_bytes == 5_000
    assert list(work.iterdir()) == []
    assert journal(appdata) == []


def test_enospc_during_replace_becomes_insufficient_space(
    work: Path,
    appdata: Path,
    clock: FakeClock,
    sleeper: FakeSleeper,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = make_store(appdata, clock, sleeper)
    dest = work / "lleno.pdf"
    pending = store.begin_write(dest, 77)
    write(pending, b"x")

    def failing_replace(src: object, dst: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("infrastructure.files.atomic_file_store.os.replace", failing_replace)
    with pytest.raises(InsufficientSpaceError) as info:
        pending.commit(_NeverCancelled())
    assert info.value.needed_bytes == 77
    monkeypatch.undo()
    pending.discard()
    assert not dest.exists()
    assert leftovers(work) == []


# --- Destino bloqueado -----------------------------------------------------------------------


@windows_only
def test_locked_destination_keeps_temp_and_allows_retry(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    dest = work / "abierto en otro programa.pdf"
    dest.write_bytes(b"original")
    pending = store.begin_write(dest, 10)
    write(pending, b"nuevo")
    with open(dest, "rb") as locker:  # otro "proceso" con el archivo abierto
        with pytest.raises(DestinationLockedError):
            pending.commit(_NeverCancelled())
        assert pending.temp_path.read_bytes() == b"nuevo"
        assert locker.read() == b"original"
    assert dest.read_bytes() == b"original"
    assert pending.commit(_NeverCancelled()) == dest  # "Reintentar" tras liberar
    assert dest.read_bytes() == b"nuevo"
    assert leftovers(work) == []


@windows_only
def test_locked_destination_can_be_saved_under_other_name(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    dest = work / "bloqueado.pdf"
    dest.write_bytes(b"original")
    other = work / "bloqueado (1).pdf"
    with open(dest, "rb"):
        with store.begin_write(dest, 10) as pending:
            write(pending, b"nuevo")
            with pytest.raises(DestinationLockedError):
                pending.commit(_NeverCancelled())
            pending.commit_to(other, _NeverCancelled())
    assert other.read_bytes() == b"nuevo"
    assert leftovers(work) == []


# --- Borrado con reintentos ------------------------------------------------------------------


@windows_only
def test_delete_retries_three_times_then_leaves_entry_in_journal(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    pending = store.begin_write(work / "x.pdf", 1)
    temp = pending.temp_path
    with open(temp, "rb"):  # impide el borrado
        pending.discard()  # no lanza error bloqueante
    assert sleeper.sleeps == [0.5, 0.5, 0.5]
    assert temp.exists()
    assert str(temp) in journal(appdata)


@windows_only
def test_delete_succeeds_on_retry_and_cleans_journal(
    work: Path, appdata: Path, clock: FakeClock
) -> None:
    holder: list[object] = []

    class ReleasingSleeper:
        def __init__(self) -> None:
            self.sleeps: list[float] = []

        def sleep(self, seconds: float) -> None:
            self.sleeps.append(seconds)
            if len(self.sleeps) == 2 and holder:
                handle = holder.pop()
                handle.close()  # type: ignore[attr-defined]

    releasing = ReleasingSleeper()
    store = AtomicFileStore(
        AppConfig(),
        clock,
        releasing,
        journal_path=appdata / "temp_journal.json",
        tmp_dir=appdata / "tmp",
    )
    pending = store.begin_write(work / "x.pdf", 1)
    holder.append(open(pending.temp_path, "rb"))
    pending.discard()
    assert releasing.sleeps == [0.5, 0.5]
    assert leftovers(work) == []
    assert journal(appdata) == []


# --- Huérfanos ---------------------------------------------------------------------------------


def test_cleanup_orphans_removes_only_own_files(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    tmp = appdata / "tmp"
    tmp.mkdir()
    (tmp / "ocr-viejo.pdf").write_bytes(b"x")
    (tmp / ".foliopdf-viejo.tmp").write_bytes(b"x")
    (tmp / "notas del usuario.txt").write_bytes(b"mio")
    orphan_in_user_folder = work / ".foliopdf-abc123.tmp"
    orphan_in_user_folder.write_bytes(b"x")
    user_file = work / "tesis ñ.pdf"
    user_file.write_bytes(b"mio")
    (appdata / "temp_journal.json").write_text(
        json.dumps([str(orphan_in_user_folder), str(user_file), str(work / "no existe.tmp")]),
        encoding="utf-8",
    )
    report = store.cleanup_orphans(2.0)
    assert report.removed == 3
    assert report.failed == 0
    assert report.budget_exhausted is False
    assert user_file.read_bytes() == b"mio"
    assert (tmp / "notas del usuario.txt").read_bytes() == b"mio"
    assert not orphan_in_user_folder.exists()
    assert sorted(p.name for p in tmp.iterdir()) == ["notas del usuario.txt"]


def test_cleanup_orphans_keeps_active_temps(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    pending = store.begin_write(work / "en curso.pdf", 1)
    with store.make_ocr_temp(".pdf") as ocr:
        ocr.path.write_bytes(b"x")
        report = store.cleanup_orphans(2.0)
        assert report.removed == 0
        assert ocr.path.exists()
    assert pending.temp_path.exists()
    pending.discard()


def test_cleanup_orphans_respects_budget(work: Path, appdata: Path) -> None:
    store = AtomicFileStore(
        AppConfig(),
        _TickingClock(1.0),
        FakeSleeper(FakeClock()),
        journal_path=appdata / "temp_journal.json",
        tmp_dir=appdata / "tmp",
    )
    tmp = appdata / "tmp"
    tmp.mkdir()
    for i in range(10):
        (tmp / f"ocr-{i}.pdf").write_bytes(b"x")
    report = store.cleanup_orphans(3.5)
    assert report.budget_exhausted is True
    assert 0 < report.removed < 10
    assert len(list(tmp.iterdir())) == 10 - report.removed


def test_cleanup_orphans_with_empty_state_is_noop(
    appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    report = make_store(appdata, clock, sleeper).cleanup_orphans(2.0)
    assert (report.removed, report.failed, report.budget_exhausted) == (0, 0, False)


# --- Temporales de OCR y lectura -------------------------------------------------------------


def test_make_ocr_temp_lives_in_own_dir_and_is_removed(
    appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    with store.make_ocr_temp(".pdf") as temp:
        assert temp.path.parent == appdata / "tmp"
        assert temp.path.name.startswith("ocr-") and temp.path.suffix == ".pdf"
        temp.path.write_bytes(b"x")
        assert str(temp.path) in journal(appdata)
    assert not temp.path.exists()
    assert journal(appdata) == []


def test_stat_input_read_header_exists_and_list_names(
    work: Path, appdata: Path, clock: FakeClock, sleeper: FakeSleeper
) -> None:
    store = make_store(appdata, clock, sleeper)
    pdf = work / "documento ñ.pdf"
    pdf.write_bytes(b"%PDF-1.7 resto")
    stat = store.stat_input(pdf)
    assert (stat.exists, stat.is_regular_file, stat.is_readable, stat.size_bytes) == (
        True,
        True,
        True,
        14,
    )
    assert store.read_header(pdf, 5) == b"%PDF-"
    assert store.exists(pdf)
    assert store.list_names(work) == frozenset({pdf.name})
    assert store.list_names(work / "no existe") == frozenset()

    missing = store.stat_input(work / "nada.pdf")
    assert (missing.exists, missing.is_regular_file, missing.is_readable) == (False, False, False)
    folder = store.stat_input(work)
    assert folder.exists and not folder.is_regular_file and not folder.is_readable
    with pytest.raises(InputUnreadableError):
        store.read_header(work / "nada.pdf", 5)


# --- Reloj, subprocesos y URL ----------------------------------------------------------------


def test_system_clock_is_monotonic_and_sleeper_waits() -> None:
    clock = SystemClock()
    before = clock.monotonic()
    SystemSleeper().sleep(0.05)
    assert clock.monotonic() - before >= 0.02


def test_subprocess_runner_uses_argument_list_without_shell(work: Path) -> None:
    runner = SubprocessRunner()
    argv = [sys.executable, "-c", "import sys; print(sys.argv[1])", "hola ñandú & echo no"]
    handle = runner.start(argv, cwd=work)
    stdout, _ = handle.communicate(None, 30)
    assert stdout.decode(errors="replace").strip() != ""
    assert handle.poll() == 0
    with pytest.raises(ValueError):
        runner.start("python -V", cwd=None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        runner.start([], cwd=None)


def test_subprocess_handle_timeout_and_kill() -> None:
    import subprocess

    handle = SubprocessRunner().start([sys.executable, "-c", "import time; time.sleep(30)"], cwd=None)
    with pytest.raises(subprocess.TimeoutExpired):
        handle.communicate(None, 0.2)
    handle.kill()
    handle.communicate(None, 10)
    assert handle.poll() is not None


@windows_only
def test_url_opener_returns_false_when_startfile_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(path: str) -> None:
        raise OSError("sin aplicación asociada")

    monkeypatch.setattr("infrastructure.system.url_opener.os.startfile", failing, raising=False)
    assert WindowsUrlOpener().open_url("mailto:a@b.c") is False


@windows_only
def test_url_opener_returns_true_when_startfile_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(
        "infrastructure.system.url_opener.os.startfile", opened.append, raising=False
    )
    assert WindowsUrlOpener().open_url("mailto:a@b.c") is True
    assert opened == ["mailto:a@b.c"]
