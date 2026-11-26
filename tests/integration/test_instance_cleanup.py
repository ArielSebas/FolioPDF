"""Dos instancias de FolioPDF: la segunda no borra los temporales vivos de la primera.

Reproduce el fallo de la auditoría: dos almacenes comparten el journal y la carpeta ``tmp``; la
limpieza de huérfanos de la segunda instancia borraba el OCR y la salida parcial de la primera.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from application.use_cases.cleanup_orphans import CleanupOrphans
from domain.config import AppConfig
from infrastructure.files.atomic_file_store import AtomicFileStore
from infrastructure.system.clock import SystemClock, SystemSleeper
from infrastructure.system.instance_lock import FileInstanceLock

pytestmark = pytest.mark.integration


class Instance:
    """Lo que tiene cada proceso de FolioPDF: su almacén, su candado y su limpieza."""

    def __init__(self, data: Path) -> None:
        config = AppConfig()
        clock = SystemClock()
        self.files = AtomicFileStore(
            config,
            clock,
            SystemSleeper(),
            journal_path=data / "temp_journal.json",
            tmp_dir=data / "tmp",
        )
        self.lock = FileInstanceLock(data)
        self.cleanup = CleanupOrphans(self.files, clock, config, self.lock)


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "AppData ñ" / "FolioPDF"


@pytest.fixture
def destination(tmp_path: Path) -> Path:
    folder = tmp_path / "Documentos"
    folder.mkdir()
    return folder


def start_operation(instance: Instance, destination: Path) -> tuple[Path, Path]:
    ocr = instance.files.make_ocr_temp(".pdf")
    ocr.path.write_bytes(b"%PDF- cedula")
    pending = instance.files.begin_write(destination / "salida.docx", 10)
    pending.temp_path.write_bytes(b"parcial")
    return ocr.path, pending.temp_path


def test_second_instance_skips_cleanup_and_keeps_live_temporaries(data: Path, destination: Path) -> None:
    first, second = Instance(data), Instance(data)
    assert first.lock.register()
    ocr, partial = start_operation(first, destination)
    assert second.lock.register()  # arranca sin bloquearse ni fallar
    report = second.cleanup.execute()
    assert (report.removed, report.failed) == (0, 0)
    assert ocr.exists() and partial.exists()
    first.lock.release()
    second.lock.release()


def test_a_lone_instance_cleans_the_orphans_of_a_crashed_one(data: Path, destination: Path) -> None:
    crashed = Instance(data)
    crashed.lock.register()
    ocr, partial = start_operation(crashed, destination)
    crashed.lock.release()  # equivale a la caída: el sistema libera el candado y no hubo limpieza
    fresh = Instance(data)
    assert fresh.lock.register()
    report = fresh.cleanup.execute()
    assert report.removed == 2
    assert not ocr.exists() and not partial.exists()
    fresh.lock.release()


def test_staggered_instances_never_clean_while_another_is_alive(data: Path, destination: Path) -> None:
    """A abre, B abre, A se cierra y C abre mientras B convierte: C no debe limpiar."""
    a, b, c = Instance(data), Instance(data), Instance(data)
    a.lock.register()
    b.lock.register()
    ocr, partial = start_operation(b, destination)
    a.lock.release()
    c.lock.register()
    c.cleanup.execute()
    assert ocr.exists() and partial.exists()
    b.lock.release()
    c.lock.release()
