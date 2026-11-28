"""Coordina la barra de búsqueda, el servicio en segundo plano y los resaltados del visor."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from domain.text_search import SearchMatch, SearchResult, normalize_query
from ui.viewer.document_text_service import DocumentTextService
from ui.viewer.search_bar import SearchBar
from ui.viewer.viewer_widget import ViewerWidget


class SearchController(QObject):
    """Estado de la búsqueda: documento, coincidencias y la coincidencia activa.

    Cerrar la barra o cambiar de PDF borra coincidencias y resaltados. Al cerrar la barra se
    conserva el texto escrito (Ctrl+F lo vuelve a seleccionar); al cambiar de PDF se vacía.
    """

    visibility_changed = Signal(bool)

    def __init__(
        self,
        viewer: ViewerWidget,
        bar: SearchBar,
        service: DocumentTextService,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._viewer = viewer
        self._bar = bar
        self._service = service
        self._path: Path | None = None
        self._matches: tuple[SearchMatch, ...] = ()
        self._positions: list[int] = []  # posición de cada coincidencia dentro de su página
        self._active = -1
        self._truncated = False
        self._token = 0
        bar.query_changed.connect(self._on_query)
        bar.next_requested.connect(self.next_match)
        bar.previous_requested.connect(self.previous_match)
        bar.close_requested.connect(self.close_bar)
        service.search_finished.connect(self._on_finished)
        service.search_failed.connect(self._on_failed)

    # -- estado de solo lectura ------------------------------------------------------------

    @property
    def matches(self) -> tuple[SearchMatch, ...]:
        return self._matches

    @property
    def active_index(self) -> int:
        """Posición (base 0) de la coincidencia activa, o -1 si no hay."""
        return self._active

    @property
    def is_open(self) -> bool:
        return not self._bar.isHidden()

    # -- documento ---------------------------------------------------------------------------

    def set_document(self, path: Path | None) -> None:
        """Otro PDF (o ninguno): oculta la barra, vacía el campo y borra todo resaltado."""
        self._path = path
        self._service.invalidate()
        self._reset_results()
        self._bar.clear_query()
        self._set_open(False)

    # -- barra -------------------------------------------------------------------------------

    def open_bar(self) -> None:
        """Ctrl+F: muestra la barra con el foco en el campo y el texto previo seleccionado."""
        if self._path is None or not self._viewer.has_document():
            return
        was_open = self.is_open
        self._set_open(True)
        self._bar.focus_field()
        if not was_open and normalize_query(self._bar.query):
            self._on_query(self._bar.query)

    def close_bar(self) -> None:
        """Esc o «Cerrar»: oculta la barra y limpia coincidencias y resaltados."""
        self._service.cancel_search()
        self._reset_results()
        self._bar.set_status(0, 0)
        self._set_open(False)
        self._viewer.setFocus()

    def next_match(self) -> None:
        self._step(1)

    def previous_match(self) -> None:
        self._step(-1)

    # -- internos ----------------------------------------------------------------------------

    def _set_open(self, opened: bool) -> None:
        if opened == self.is_open:
            return
        self._bar.setVisible(opened)
        self.visibility_changed.emit(opened)

    def _reset_results(self) -> None:
        self._token = 0
        self._matches = ()
        self._positions = []
        self._active = -1
        self._truncated = False
        self._viewer.clear_search_highlights()

    def _on_query(self, text: str) -> None:
        query = normalize_query(text)
        if not query or self._path is None:
            self._service.cancel_search()
            self._reset_results()
            self._bar.set_status(0, 0)
            return
        self._bar.mark_submitted(text)
        self._bar.set_status(0, 0, searching=True)
        self._token = self._service.search(self._path, query)

    def _on_failed(self, token: int) -> None:
        if token != self._token:
            return
        self._reset_results()
        self._bar.show_failure()

    def _on_finished(self, token: int, result: object) -> None:
        if token != self._token or not isinstance(result, SearchResult):
            return
        self._matches = result.matches
        self._truncated = result.truncated
        counts: dict[int, int] = {}
        self._positions = []
        for match in self._matches:
            position = counts.get(match.page_index, 0)
            counts[match.page_index] = position + 1
            self._positions.append(position)
        if not self._matches:
            self._active = -1
            self._viewer.clear_search_highlights()
            self._bar.set_status(0, 0)
            return
        first_visible = max(0, self._viewer.current_page - 1)
        self._active = next(
            (i for i, m in enumerate(self._matches) if m.page_index >= first_visible), 0
        )
        self._show_active()

    def _step(self, direction: int) -> None:
        if not self._matches:
            return
        self._active = (self._active + direction) % len(self._matches)
        self._show_active()

    def _show_active(self) -> None:
        match = self._matches[self._active]
        self._viewer.set_search_highlights(
            ((m.page_index, m.rect) for m in self._matches),
            (match.page_index, self._positions[self._active]),
        )
        self._bar.set_status(
            self._active + 1, len(self._matches), truncated=self._truncated
        )
        self._viewer.reveal_rect(match.page_index, match.rect)
