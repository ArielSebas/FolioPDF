"""Avisa al ``ThemeController`` cuando Windows cambia su tema o su color de acento.

Escucha los mensajes nativos de tema y color de Windows. Windows suele enviarlos en ráfagas, así
que se agrupan con un temporizador (*debounce*) antes de llamar a
``ThemeController.refresh_from_system``. Esa llamada relee el sistema por el puerto del tema
(``SystemThemePort``): este módulo no toca el Registro.

Los mensajes llegan por dos vías: el filtro nativo de la aplicación y ``MainWindow.nativeEvent``
(Windows envía ``WM_SETTINGCHANGE`` y ``WM_DWMCOLORIZATIONCOLORCHANGED`` directo a la ventana, y
el filtro de la aplicación puede no verlos). Como respaldo, al volver a enfocar FolioPDF
(``ApplicationActivate``) también se programa un refresco: no hace nada si ni el tema ni el acento
siguen a Windows, y no repinta si nada cambió. Es un detalle estético: nunca lanza excepciones.
"""
from __future__ import annotations

import logging
import sys
from typing import Final

from PySide6.QtCore import QAbstractNativeEventFilter, QByteArray, QEvent, QObject, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from ui.styles.theme_controller import ThemeController

_LOGGER = logging.getLogger("foliopdf.ui.theme_watcher")

WM_SYSCOLORCHANGE: Final = 0x0015
WM_SETTINGCHANGE: Final = 0x001A
WM_THEMECHANGED: Final = 0x031A
WM_DWMCOLORIZATIONCOLORCHANGED: Final = 0x0320
DEBOUNCE_MS: Final = 150
_THEME_MESSAGES: Final = frozenset(
    {WM_SYSCOLORCHANGE, WM_SETTINGCHANGE, WM_THEMECHANGED, WM_DWMCOLORIZATIONCOLORCHANGED}
)
_WINDOWS_EVENT_TYPES: Final = (b"windows_generic_MSG", b"windows_dispatcher_MSG")
_WINDOWS_PLATFORM: Final = "windows"


def is_theme_message(message_id: object) -> bool:
    """``True`` si el mensaje de Windows puede significar un cambio de tema o de acento."""
    return isinstance(message_id, int) and not isinstance(message_id, bool) and message_id in _THEME_MESSAGES


def _event_type_bytes(event_type: object) -> bytes:
    if isinstance(event_type, QByteArray):
        return bytes(event_type.data())
    if isinstance(event_type, bytes | bytearray):
        return bytes(event_type)
    return b""


def _address(message: object) -> int | None:
    """Dirección del ``MSG`` nativo. Qt entrega un entero o un ``VoidPtr`` (que admite ``int``)."""
    if message is None or isinstance(message, bool | str | bytes | float):
        return None
    try:
        address = int(message)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None
    return address if address > 0 else None


class _ActivationFilter(QObject):
    """Detecta que FolioPDF vuelve a estar en primer plano."""

    def __init__(self, watcher: WindowsThemeWatcher, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._watcher = watcher

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ApplicationActivate:
            self._watcher.schedule_refresh()
        return False


class WindowsThemeWatcher(QAbstractNativeEventFilter):
    """Filtro de eventos nativos con *debounce*. ``handle_message`` se puede probar sin Win32."""

    def __init__(
        self, controller: ThemeController, parent: QObject | None = None, debounce_ms: int = DEBOUNCE_MS
    ) -> None:
        super().__init__()
        self._controller = controller
        self._timer = QTimer(parent if parent is not None else controller)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._refresh)
        self._app: QApplication | None = None
        self._activation = _ActivationFilter(self, self._timer)

    @property
    def pending(self) -> bool:
        """Hay un cambio detectado que aún espera a que pase la ráfaga."""
        return self._timer.isActive()

    def install(self, app: QApplication) -> None:
        self._app = app
        app.installNativeEventFilter(self)
        app.installEventFilter(self._activation)
        app.aboutToQuit.connect(self.uninstall)

    def uninstall(self) -> None:
        """Quita el filtro y cancela cualquier refresco pendiente (también en pruebas)."""
        self._timer.stop()
        app, self._app = self._app, None
        if app is not None:
            try:
                app.removeNativeEventFilter(self)
                app.removeEventFilter(self._activation)
            except RuntimeError:  # la aplicación ya se destruyó
                pass

    def schedule_refresh(self) -> None:
        """Programa un refresco; una ráfaga de avisos produce uno solo."""
        self._timer.start()  # reinicia la cuenta

    def handle_message(self, message_id: object) -> bool:
        """Programa un refresco si el mensaje es de tema. Devuelve si lo era."""
        if not is_theme_message(message_id):
            return False
        self.schedule_refresh()
        return True

    def handle_native_event(self, event_type: object, message: object) -> bool:
        """Interpreta un evento nativo de Windows (``MSG``) y programa un refresco si es de tema.

        Sirve tanto para el filtro de la aplicación como para ``MainWindow.nativeEvent``. Nunca
        lanza ni consume el evento.
        """
        try:
            address = _address(message)
            if _event_type_bytes(event_type) not in _WINDOWS_EVENT_TYPES or address is None:
                return False
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(address)
            return self.handle_message(int(msg.message))
        except Exception:  # noqa: BLE001 - un mensaje raro nunca debe afectar a la aplicación
            _LOGGER.debug("Tema: mensaje nativo no interpretable", exc_info=True)
            return False

    def nativeEventFilter(
        self, eventType: QByteArray | bytes | bytearray | memoryview, message: int
    ) -> tuple[bool, int]:
        self.handle_native_event(eventType, message)
        return False, 0  # nunca consume el mensaje

    def _refresh(self) -> None:
        try:
            self._controller.refresh_from_system()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Tema: no se pudo sincronizar con Windows", exc_info=True)


def install_theme_watcher(app: QApplication, controller: ThemeController) -> WindowsThemeWatcher | None:
    """Instala el observador solo en Windows real (no en pruebas ni en otras plataformas)."""
    try:
        if sys.platform != "win32" or QGuiApplication.platformName() != _WINDOWS_PLATFORM:
            return None
        watcher = WindowsThemeWatcher(controller, parent=app)
        watcher.install(app)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Tema: no se pudo instalar el observador de Windows", exc_info=True)
        return None
    controller.attach_watcher(watcher)
    return watcher
