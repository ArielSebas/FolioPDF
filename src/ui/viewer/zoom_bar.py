"""Barra de zoom: slider con límites de la configuración, porcentaje y "Ajustar al ancho"."""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

from domain.config import ZoomConfig
from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton

_CENTI: Final = 100  # el dominio expresa el zoom en centésimas de porcentaje
_DEFAULT_ZOOM_CENTI: Final = 10_000
DRAG_EMIT_INTERVAL_MS: Final = 50  # mientras se arrastra el deslizador, un aviso cada tanto


class ZoomBar(QWidget):
    zoom_changed = Signal(int)  # centésimas de porcentaje, por acción de la persona
    zoom_in_requested = Signal()
    zoom_out_requested = Signal()
    fit_width_requested = Signal()

    def __init__(self, zoom: ZoomConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.zoom_out_button = RibbonToolButton(ribbon.ZOOM_OUT)
        self.zoom_in_button = RibbonToolButton(ribbon.ZOOM_IN)
        self.fit_width_button = RibbonToolButton(ribbon.FIT_WIDTH, "fit_width")
        self.zoom_out_button.set_symbol(ribbon.SYMBOL_ZOOM_OUT)
        self.zoom_in_button.set_symbol(ribbon.SYMBOL_ZOOM_IN)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName(strings_es.Viewer.ZOOM_LABEL)
        self.slider.setMinimumWidth(100)
        self.percent_label = QLabel()
        self.percent_label.setMinimumWidth(48)
        self._updating = False
        self._pending_percent: int | None = None  # último valor pendiente de avisar durante un arrastre
        self._last_emitted: int | None = None
        self._drag_timer = QTimer(self)
        self._drag_timer.setSingleShot(True)
        self._drag_timer.setInterval(DRAG_EMIT_INTERVAL_MS)
        self._drag_timer.timeout.connect(self._emit_pending)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        for widget in (
            self.zoom_out_button,
            self.slider,
            self.percent_label,
            self.zoom_in_button,
            self.fit_width_button,
        ):
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)

        self.configure(zoom if zoom is not None else ZoomConfig())
        self.zoom_in_button.clicked.connect(self.zoom_in_requested)
        self.zoom_out_button.clicked.connect(self.zoom_out_requested)
        self.fit_width_button.clicked.connect(self.fit_width_requested)
        self.slider.valueChanged.connect(self._on_slider_changed)
        self.slider.sliderReleased.connect(self._on_slider_released)
        self.set_document_open(False)

    def configure(self, zoom: ZoomConfig) -> None:
        """Límites y paso del slider (en porcentaje entero) tomados de la configuración."""
        step = max(1, zoom.step_centi_percent // _CENTI)
        self._updating = True
        self.slider.setRange(zoom.min_centi_percent // _CENTI, zoom.max_centi_percent // _CENTI)
        self.slider.setSingleStep(step)
        self.slider.setPageStep(step)
        self._updating = False
        self.set_zoom(min(max(_DEFAULT_ZOOM_CENTI, zoom.min_centi_percent), zoom.max_centi_percent))

    def set_zoom(self, centi_percent: int) -> None:
        """Refleja el zoom actual sin emitir ``zoom_changed``."""
        self._updating = True
        self.slider.setValue(round(centi_percent / _CENTI))
        self._updating = False
        self._drag_timer.stop()
        self._pending_percent = None
        self._last_emitted = self.slider.value()  # ya es el zoom vigente: no hay nada que avisar
        self._show_percent(self.slider.value())

    def set_document_open(self, document_open: bool) -> None:
        for button in (self.zoom_out_button, self.zoom_in_button, self.fit_width_button):
            button.set_document_open(document_open)
        self.slider.setEnabled(document_open)

    def _show_percent(self, percent: int) -> None:
        self.percent_label.setText(strings_es.Viewer.ZOOM_PERCENT.format(percent=percent))

    def _on_slider_changed(self, percent: int) -> None:
        self._show_percent(percent)  # el porcentaje se ve al instante, también al arrastrar
        if self._updating:
            return
        if self.slider.isSliderDown():
            # Arrastrando: se agrupan los avisos para no recalcular el visor en cada píxel.
            self._pending_percent = percent
            if not self._drag_timer.isActive():
                self._drag_timer.start()
            return
        self._emit(percent)  # teclado, rueda, botones o ``setValue``: inmediato, como siempre

    def _emit(self, percent: int) -> None:
        self._last_emitted = percent
        self.zoom_changed.emit(percent * _CENTI)

    def _emit_pending(self) -> None:
        percent, self._pending_percent = self._pending_percent, None
        if percent is not None and percent != self._last_emitted:
            self._emit(percent)

    def _on_slider_released(self) -> None:
        """Al soltar: se entrega ya el valor final si difiere del último avisado."""
        self._drag_timer.stop()
        self._pending_percent = None
        final = self.slider.value()
        if final != self._last_emitted:
            self._emit(final)
