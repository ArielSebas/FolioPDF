"""``page_metrics`` cede el GIL por tiempo: «Analizando páginas» no congela la interfaz."""
from __future__ import annotations

from pathlib import Path

import pymupdf

from infrastructure.pdf.gil_yield import YIELD_BUDGET_S, YIELD_PAUSE_S, GilYield
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter


class FakeClock:
    """Cada lectura del reloj avanza ``step``; cada ``sleep`` suma su pausa."""

    def __init__(self, step: float) -> None:
        self.now = 1000.0
        self.step = step
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        self.now += self.step
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_pdf(path: Path, pages: int) -> Path:
    doc = pymupdf.open()
    for number in range(pages):
        doc.new_page().insert_text((72, 100), f"Página {number + 1}")
    doc.save(str(path))
    doc.close()
    return path


def analyse(adapter: PyMuPdfAdapter, path: Path, pages: int) -> list[int]:
    handle = adapter.open(path)
    try:
        return [adapter.page_metrics(handle, index).non_blank_chars for index in range(pages)]
    finally:
        handle.close()


def test_the_budget_is_twelve_milliseconds_and_the_pause_four() -> None:
    assert YIELD_BUDGET_S == 0.012 and YIELD_PAUSE_S == 0.004


def test_a_light_burst_never_sleeps(tmp_path: Path) -> None:
    clock = FakeClock(step=0.0001)
    adapter = PyMuPdfAdapter(gil_yield=GilYield(clock=clock.monotonic, sleep=clock.sleep))
    analyse(adapter, make_pdf(tmp_path / "ligero.pdf", 30), 30)
    assert clock.sleeps == []


def test_a_slow_analysis_yields_after_every_page(tmp_path: Path) -> None:
    clock = FakeClock(step=0.013)  # cada comprobación «tarda» 13 ms: ya pasó el presupuesto
    adapter = PyMuPdfAdapter(gil_yield=GilYield(clock=clock.monotonic, sleep=clock.sleep))
    counts = analyse(adapter, make_pdf(tmp_path / "pesado.pdf", 25), 25)
    assert clock.sleeps == [YIELD_PAUSE_S] * 25
    assert all(count > 0 for count in counts)  # la cesión no altera el resultado


def test_the_budget_groups_several_pages_per_pause(tmp_path: Path) -> None:
    clock = FakeClock(step=0.005)
    adapter = PyMuPdfAdapter(gil_yield=GilYield(clock=clock.monotonic, sleep=clock.sleep))
    analyse(adapter, make_pdf(tmp_path / "medio.pdf", 20), 20)
    assert 1 <= len(clock.sleeps) < 20 and set(clock.sleeps) == {YIELD_PAUSE_S}


def test_the_helper_resets_its_clock_after_sleeping() -> None:
    clock = FakeClock(step=0.0)
    gil = GilYield(clock=clock.monotonic, sleep=clock.sleep)
    gil.tick()
    clock.now += 0.011
    gil.tick()
    assert clock.sleeps == []
    clock.now += 0.002
    gil.tick()
    assert clock.sleeps == [YIELD_PAUSE_S]
    gil.tick()
    assert clock.sleeps == [YIELD_PAUSE_S]


def test_the_default_adapter_keeps_working_without_injection(tmp_path: Path) -> None:
    adapter = PyMuPdfAdapter()
    assert all(count > 0 for count in analyse(adapter, make_pdf(tmp_path / "normal.pdf", 5), 5))
