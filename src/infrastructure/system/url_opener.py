"""Apertura de URL con la aplicación predeterminada de Windows (``os.startfile``)."""
from __future__ import annotations

import os


class WindowsUrlOpener:
    def open_url(self, url: str) -> bool:
        """Devuelve ``False`` si Windows no tiene aplicación que atienda la URL."""
        try:
            os.startfile(url)
        except OSError:
            return False
        return True
