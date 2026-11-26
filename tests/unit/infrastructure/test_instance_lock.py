"""Candado de instancia: presencia de varias copias de FolioPDF sin bloquear a ninguna."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from infrastructure.system.instance_lock import MAX_INSTANCES, FileInstanceLock

SRC = Path(__file__).resolve().parents[3] / "src"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "Datos locales ñ"
    path.mkdir()
    return path


def test_a_lone_instance_is_the_only_one(folder: Path) -> None:
    lock = FileInstanceLock(folder)
    assert lock.register()
    assert lock.is_only_instance()
    lock.release()


def test_is_only_instance_registers_by_itself(folder: Path) -> None:
    lock = FileInstanceLock(folder)
    assert lock.is_only_instance()
    other = FileInstanceLock(folder)
    assert other.register()
    assert not lock.is_only_instance()  # la primera ya estaba registrada y ve a la segunda
    lock.release()
    other.release()


def test_second_instance_registers_without_blocking_and_both_see_each_other(folder: Path) -> None:
    first, second = FileInstanceLock(folder), FileInstanceLock(folder)
    assert first.register()
    started = time.monotonic()
    assert second.register()  # no se bloquea ni falla al arrancar
    assert time.monotonic() - started < 2.0
    assert not first.is_only_instance()
    assert not second.is_only_instance()
    first.release()
    second.release()


def test_releasing_leaves_the_remaining_instance_alone(folder: Path) -> None:
    first, second = FileInstanceLock(folder), FileInstanceLock(folder)
    first.register()
    second.register()
    first.release()
    assert second.is_only_instance()
    first.release()  # idempotente
    third = FileInstanceLock(folder)
    assert third.register()
    assert not second.is_only_instance()
    second.release()
    assert third.is_only_instance()
    third.release()


def test_register_is_idempotent_and_reusable_after_release(folder: Path) -> None:
    lock = FileInstanceLock(folder)
    assert lock.register() and lock.register()
    lock.release()
    assert lock.register()
    lock.release()
    assert FileInstanceLock(folder).is_only_instance()


def test_a_crashed_instance_releases_its_lock(folder: Path) -> None:
    code = (
        "import sys, time\n"
        f"sys.path.insert(0, {str(SRC)!r})\n"
        "from pathlib import Path\n"
        "from infrastructure.system.instance_lock import FileInstanceLock\n"
        f"lock = FileInstanceLock(Path({str(folder)!r}))\n"
        "assert lock.register()\n"
        "print('listo', flush=True)\n"
        "time.sleep(60)\n"
    )
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "listo"
        mine = FileInstanceLock(folder)
        assert mine.register()
        assert not mine.is_only_instance()  # otro proceso vivo
        child.kill()  # caída brusca: sin release
        child.wait(timeout=10)
        # Windows libera el candado de un proceso caído de forma asíncrona (unos milisegundos):
        # mientras tanto la respuesta es "no soy la única", que es el lado seguro.
        deadline = time.monotonic() + 10
        while not mine.is_only_instance() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert mine.is_only_instance()
        mine.release()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
        if child.stdout is not None:
            child.stdout.close()


def test_unusable_directory_never_raises_and_is_never_the_only_instance(tmp_path: Path) -> None:
    blocker = tmp_path / "es un archivo"
    blocker.write_text("x", encoding="utf-8")
    lock = FileInstanceLock(blocker / "datos")
    assert lock.register() is False
    assert lock.is_only_instance() is False
    lock.release()


def test_when_every_slot_is_taken_registration_fails_without_raising(folder: Path) -> None:
    holders = [FileInstanceLock(folder) for _ in range(MAX_INSTANCES)]
    assert all(holder.register() for holder in holders)
    extra = FileInstanceLock(folder)
    assert extra.register() is False
    assert extra.is_only_instance() is False
    for holder in holders:
        holder.release()
    assert extra.is_only_instance()
    extra.release()


def test_lock_files_are_released_so_the_folder_can_be_deleted(folder: Path) -> None:
    lock = FileInstanceLock(folder)
    lock.register()
    lock.release()
    for path in folder.glob("instance-*.lock"):
        path.unlink()  # en Windows falla con PermissionError si quedó un descriptor abierto
    assert list(folder.glob("instance-*.lock")) == []
