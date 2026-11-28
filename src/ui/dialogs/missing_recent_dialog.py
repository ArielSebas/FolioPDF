"""Diálogo para un archivo reciente que ya no está: buscar, ubicar a mano o quitarlo.

La búsqueda corre en un hilo aparte y solo propone candidatos: nada se abre hasta que la
persona elige uno de la lista y pulsa «Abrir seleccionado». Cerrar la ventana o «Cancelar»
no cambia nada.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from PySide6.QtCore import QThreadPool, Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QAbstractScrollArea,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from application.cancellation import CancellationToken, ThreadingCancellationToken
from ui import strings_es
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

SEARCH_WAIT_MS: Final = 4000
MIN_DIALOG_WIDTH: Final = 520

SearchFn = Callable[[CancellationToken], Sequence[Path]]
LocateFn = Callable[[], Path | None]


class MissingChoice(StrEnum):
    CANCEL = "CANCEL"
    REMOVE = "REMOVE"
    LOCATE = "LOCATE"
    OPEN_FOUND = "OPEN_FOUND"


@dataclass(frozen=True)
class MissingRecentOutcome:
    """Lo que eligió la persona. ``path`` viene con ``OPEN_FOUND`` y, si el diálogo recibió un
    selector, también con ``LOCATE`` (el archivo que se eligió a mano)."""

    choice: MissingChoice
    path: Path | None = None


class MissingRecentDialog(QDialog):
    def __init__(
        self,
        missing: Path,
        search: SearchFn,
        parent: QWidget | None = None,
        *,
        locate: LocateFn | None = None,
    ) -> None:
        """``locate`` abre el selector de archivos sin cerrar el diálogo: si devuelve ``None``
        (la persona canceló) el diálogo sigue abierto tal como estaba. Sin ``locate``, «Ubicar
        manualmente…» cierra con ``LOCATE`` y quien llama abre el selector."""
        super().__init__(parent)
        text = strings_es.MissingRecent
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumWidth(MIN_DIALOG_WIDTH)
        self._search = search
        self._locate = locate
        self._token: ThreadingCancellationToken | None = None
        self._generation = 0
        self._closing = False
        self.outcome = MissingRecentOutcome(MissingChoice.CANCEL)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._dispatcher = UiDispatcher(parent=self)

        self.message_label = QLabel(text.TEXT.format(name=missing.name))
        self.message_label.setWordWrap(True)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        self.results = QListWidget()
        self.results.setVisible(False)
        self.results.setMaximumHeight(130)
        # Rutas largas no ensanchan el diálogo: se recortan en el medio.
        self.results.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        self.results.setMinimumHeight(70)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.results.currentRowChanged.connect(self._on_row_changed)
        self.results.itemDoubleClicked.connect(lambda _item: self._open_selected())

        self.search_button = self._button(text.SEARCH.label, text.SEARCH.tooltip)
        self.locate_button = self._button(text.LOCATE.label, text.LOCATE.tooltip)
        self.remove_button = self._button(text.REMOVE.label, text.REMOVE.tooltip)
        self.cancel_button = self._button(text.CANCEL, "")
        self.open_selected_button = self._button(
            text.OPEN_SELECTED.label, text.OPEN_SELECTED.tooltip
        )
        self.open_selected_button.setVisible(False)
        self.open_selected_button.setEnabled(False)
        self.search_button.setDefault(True)

        self.search_button.clicked.connect(self._start_search)
        self.locate_button.clicked.connect(self._on_locate)
        self.remove_button.clicked.connect(lambda: self._finish(MissingChoice.REMOVE))
        self.cancel_button.clicked.connect(self.reject)
        self.open_selected_button.clicked.connect(self._open_selected)

        row = QHBoxLayout()
        self._buttons = (
            self.open_selected_button,
            self.search_button,
            self.locate_button,
            self.remove_button,
            self.cancel_button,
        )
        for button in self._buttons:
            row.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.message_label)
        layout.addWidget(self.status_label)
        layout.addWidget(self.results)
        layout.addLayout(row)

    @staticmethod
    def _button(label: str, tooltip: str) -> QPushButton:
        button = QPushButton(label)
        if tooltip:
            button.setToolTip(tooltip)
        return button

    # -- búsqueda -------------------------------------------------------------------------

    def _start_search(self) -> None:
        text = strings_es.MissingRecent
        self.search_button.setEnabled(False)
        self.status_label.setText(text.SEARCHING)
        self.status_label.setVisible(True)
        self._fit()
        token = ThreadingCancellationToken()
        self._token = token
        self._generation += 1
        generation = self._generation
        search = self._search

        def work() -> None:
            try:
                found: tuple[Path, ...] = tuple(search(token))
            except Exception:  # noqa: BLE001 - sin resultados, no error para la persona
                found = ()
            self._dispatcher.post(lambda: self._on_results(generation, found))

        self._dispatcher.begin()
        self._pool.start(DispatchedTask(work, self._dispatcher))

    def wait_search(self, timeout_ms: int = SEARCH_WAIT_MS) -> bool:
        """Espera a que termine la búsqueda y entrega su resultado (útil en pruebas)."""
        done = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return done

    def _on_results(self, generation: int, found: Sequence[Path]) -> None:
        if self._closing or generation != self._generation:
            return
        text = strings_es.MissingRecent
        if not found:
            self.status_label.setText(text.NOT_FOUND)
            self._fit()
            return
        self.status_label.setText(
            text.FOUND_ONE if len(found) == 1 else text.FOUND_MANY.format(count=len(found))
        )
        self.results.clear()
        for path in found:
            item = QListWidgetItem(str(path))
            item.setToolTip(str(path))
            self.results.addItem(item)
        self.results.setVisible(True)
        # La búsqueda ya se hizo: «Abrir seleccionado» ocupa su lugar (máximo 4 botones).
        self.search_button.setVisible(False)
        self.search_button.setDefault(False)
        self.open_selected_button.setVisible(True)
        self.open_selected_button.setDefault(True)
        self.results.setCurrentRow(0)  # solo resalta: abrir exige pulsar «Abrir seleccionado»
        self._fit()

    def _fit(self) -> None:
        """Ningún botón visible queda más estrecho que su ``sizeHint``: se calcula el ancho
        mínimo con la fila real de botones y el diálogo se ajusta."""
        self.ensurePolished()
        for button in self._buttons:
            button.ensurePolished()
            button.setMinimumWidth(button.sizeHint().width())
        layout = self.layout()
        if layout is not None:
            layout.activate()
            self.setMinimumWidth(max(MIN_DIALOG_WIDTH, layout.minimumSize().width()))
        self.adjustSize()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._fit()

    def _on_locate(self) -> None:
        """Con selector inyectado, la ventana sigue abierta mientras se elige el archivo."""
        if self._locate is None:
            self._finish(MissingChoice.LOCATE)
            return
        chosen = self._locate()
        if chosen is not None:
            self._finish(MissingChoice.LOCATE, chosen)

    def _on_row_changed(self, row: int) -> None:
        self.open_selected_button.setEnabled(row >= 0)

    # -- resultado ------------------------------------------------------------------------

    def _open_selected(self) -> None:
        item = self.results.currentItem()
        if item is None:
            return
        self._finish(MissingChoice.OPEN_FOUND, Path(item.text()))

    def _finish(self, choice: MissingChoice, path: Path | None = None) -> None:
        self.outcome = MissingRecentOutcome(choice, path)
        self.accept()

    def done(self, result: int) -> None:
        """Cancela y espera la búsqueda en curso antes de cerrar (es cooperativa y breve)."""
        self._closing = True
        if self._token is not None:
            self._token.cancel()
        self._pool.waitForDone(SEARCH_WAIT_MS)
        super().done(result)
