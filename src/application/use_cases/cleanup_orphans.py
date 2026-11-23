"""Limpieza de temporales huérfanos al iniciar, con presupuesto de tiempo."""
from __future__ import annotations

from dataclasses import replace

from application.ports.file_store import CleanupReport, FileStorePort
from application.ports.system import ClockPort
from domain.config import AppConfig


class CleanupOrphans:
    """Nunca lanza error: un fallo de limpieza no debe bloquear el inicio de la aplicación."""

    def __init__(self, files: FileStorePort, clock: ClockPort, config: AppConfig) -> None:
        self._files = files
        self._clock = clock
        self._config = config

    def execute(self) -> CleanupReport:
        budget = self._config.orphan_cleanup_budget_s
        started = self._clock.monotonic()
        try:
            report = self._files.cleanup_orphans(budget)
        except Exception:
            return CleanupReport(removed=0, failed=1, budget_exhausted=False)
        if self._clock.monotonic() - started > budget and not report.budget_exhausted:
            return replace(report, budget_exhausted=True)
        return report