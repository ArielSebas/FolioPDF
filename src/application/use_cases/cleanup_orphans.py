"""Limpieza de temporales huérfanos al iniciar, con presupuesto de tiempo."""
from __future__ import annotations

from dataclasses import replace

from application.ports.file_store import CleanupReport, FileStorePort
from application.ports.system import ClockPort, InstanceLockPort
from domain.config import AppConfig


class CleanupOrphans:
    """Nunca lanza error: un fallo de limpieza no debe bloquear el inicio de la aplicación.

    Con ``instances`` la limpieza solo corre si esta es la única instancia viva: otra instancia
    puede estar usando justo ahora temporales que no son huérfanos. Si no es la única, se omite
    sin error (la próxima vez que arranque sola se limpiará).
    """

    def __init__(
        self,
        files: FileStorePort,
        clock: ClockPort,
        config: AppConfig,
        instances: InstanceLockPort | None = None,
    ) -> None:
        self._files = files
        self._clock = clock
        self._config = config
        self._instances = instances

    def execute(self) -> CleanupReport:
        if self._instances is not None and not self._safe_is_only_instance():
            return CleanupReport(removed=0, failed=0, budget_exhausted=False)
        budget = self._config.orphan_cleanup_budget_s
        started = self._clock.monotonic()
        try:
            report = self._files.cleanup_orphans(budget)
        except Exception:
            return CleanupReport(removed=0, failed=1, budget_exhausted=False)
        if self._clock.monotonic() - started > budget and not report.budget_exhausted:
            return replace(report, budget_exhausted=True)
        return report
    def _safe_is_only_instance(self) -> bool:
        assert self._instances is not None
        try:
            return self._instances.is_only_instance()
        except Exception:
            return False  # ante la duda no se borra nada
