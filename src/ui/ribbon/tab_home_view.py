"""Pestaña "Inicio / Ver": abrir, navegar por páginas y zoom."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QStyle, QWidget

from domain.config import ZoomConfig
from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton

_CENTI = 100  # el dominio expresa el zoom en centésimas de porcentaje


class HomeTab(QWidget):
    open_requested = Signal()
    previous_page_requested = Signal()
    next_page_requested = Signal()
    zoom_in_requested = Signal()
    zoom_out_requested = Signal()
    fit_width_requested = Signal()
    zoom_changed = Signal(int)  # centésimas de porcentaje (100 % == 10_000)

    def __init__(self, zoom: ZoomConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.open_button = RibbonToolButton(ribbon.OPEN, QStyle.StandardPixmap.SP_DialogOpenButton)
        self.previous_button = RibbonToolButton(
            ribbon.PREVIOUS_PAGE, QStyle.StandardPixmap.SP_ArrowLeft
        )
        self.next_button = RibbonToolButton(ribbon.NEXT_PAGE, QStyle.StandardPixmap.SP_ArrowRight)
        self.zoom_out_button = RibbonToolButton(ribbon.ZOOM_OUT, QStyle.StandardPixmap.SP_ArrowDown)
        self.zoom_in_button = RibbonToolButton(ribbon.ZOOM_IN, QStyle.StandardPixmap.SP_ArrowUp)
        self.fit_width_button = RibbonToolButton(
            ribbon.FIT_WIDTH, QStyle.StandardPixmap.SP_FileDialogDetailedView
        )
        self.page_label = QLabel(self._page_text(0, 0))
        self.page_label.setObjectName("pageIndicator")
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setAccessibleName(strings_es.Viewer.ZOOM_LABEL)
        self.zoom_label = QLabel()
        self.zoom_label.setMinimumWidth(48)
        self._current_page = 0
        self._total_pages = 0
        self._updating = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        for widget in (
            self.open_button,
            self.previous_button,
            self.page_label,
            self.next_button,
            self.zoom_out_button,
            self.zoom_slider,
            self.zoom_label,
            self.zoom_in_button,
            self.fit_width_button,
        ):
            layout.addWidget(widget)
        layout.addStretch(1)

        self.configure_zoom(zoom if zoom is not None else ZoomConfig())
        self.open_button.clicked.connect(self.open_requested)
        self.previous_button.clicked.connect(self.previous_page_requested)
        self.next_button.clicked.connect(self.next_page_requested)
        self.zoom_in_button.clicked.connect(self.zoom_in_requested)
        self.zoom_out_button.clicked.connect(self.zoom_out_requested)
        self.fit_width_button.clicked.connect(self.fit_width_requested)
        self.zoom_slider.valueChanged.connect(self._on_slider_changed)
        self.set_document_open(False)

    @property
    def document_tools(self) -> tuple[RibbonToolButton, ...]:
        """Herramientas que requieren un PDF abierto (todas salvo "Abrir")."""
        return (
            self.previous_button,
            self.next_button,
            self.zoom_out_button,
            self.zoom_in_button,
            self.fit_width_button,
        )

    def configure_zoom(self, zoom: ZoomConfig) -> None:
        """Límites y paso del slider, en porcentaje entero, tomados de la configuración."""
        self._updating = True
        self.zoom_slider.setRange(zoom.min_centi_percent // _CENTI, zoom.max_centi_percent // _CENTI)
        step = max(1, zoom.step_centi_percent // _CENTI)
        self.zoom_slider.setSingleStep(step)
        self.zoom_slider.setPageStep(step)
        self._updating = False
        self.set_zoom(max(zoom.min_centi_percent, min(10_000, zoom.max_centi_percent)))

    def set_zoom(self, centi_percent: int) -> None:
        """Refleja el zoom actual sin emitir ``zoom_changed``."""
        percent = round(centi_percent / _CENTI)
        self._updating = True
        self.zoom_slider.setValue(percent)
        self._updating = False
        self.zoom_label.setText(strings_es.Viewer.ZOOM_PERCENT.format(percent=self.zoom_slider.value()))

    def set_document_open(self, document_open: bool) -> None:
        for button in self.document_tools:
            button.set_document_open(document_open)
        self.zoom_slider.setEnabled(document_open)
        if not document_open:
            self.set_page_state(0, 0)
        else:
            self.set_page_state(self._current_page, self._total_pages)

    def set_page_state(self, current: int, total: int) -> None:
        """Muestra "actual / total" y deshabilita anterior/siguiente en los extremos."""
        self._current_page = current
        self._total_pages = total
        self.page_label.setText(self._page_text(current, total))
        if total <= 0:
            return
        self.previous_button.setEnabled(current > 1)
        self.next_button.setEnabled(current < total)

    @staticmethod
    def _page_text(current: int, total: int) -> str:
        return strings_es.Ribbon.PAGE_INDICATOR.format(current=current, total=total)

    def _on_slider_changed(self, percent: int) -> None:
        self.zoom_label.setText(strings_es.Viewer.ZOOM_PERCENT.format(percent=percent))
        if not self._updating:
            self.zoom_changed.emit(percent * _CENTI)
