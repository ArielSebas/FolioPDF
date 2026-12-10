# -*- mode: python ; coding: utf-8 -*-
# Copyright (C) 2026 Ariel Sebastian Cuenca Paillacho
# FolioPDF se distribuye bajo GNU AGPL-3.0 (ver LICENSE).
"""Receta de PyInstaller para FolioPDF: carpeta (``--onedir``), nunca un único autoextraíble.

Genera ``dist/pyinstaller/FolioPDF/`` con dos ejecutables que comparten las mismas bibliotecas:
- ``FolioPDF.exe``: aplicación de ventana (sin consola).
- ``FolioPDF-cli.exe``: con consola, para ``--version`` y ``--check``.

Los recursos (Tesseract con ``spa``/``eng``, QSS y valores por defecto) salen de
``packaging/bundle_files.py`` y quedan bajo ``_internal/``; ``folio_app.bootstrap`` los busca
en ``sys._MEIPASS``. UPX desactivado: provoca falsos positivos de antivirus.
Uso: ``scripts/build_pyinstaller.ps1``.
"""
import sys
from pathlib import Path, PureWindowsPath

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

PACKAGING = Path(SPECPATH).resolve().parent  # noqa: F821 - SPECPATH lo define PyInstaller
ROOT = PACKAGING.parent
SRC = ROOT / "src"
sys.path.insert(0, str(PACKAGING))

from bundle_files import bundle_files  # noqa: E402

APP_NAME = "FolioPDF"
# Recursos de versión de Windows (autoría y copyright en las propiedades de cada .exe).
VERSION_GUI = str(PACKAGING / "pyinstaller" / "version_info_gui.txt")
VERSION_CLI = str(PACKAGING / "pyinstaller" / "version_info_cli.txt")
ICON = str(SRC / "ui" / "resources" / "FolioPDF.ico")  # ícono de ambos .exe (y del acceso directo)

datas = [(str(source), str(relative.parent)) for source, relative in bundle_files(ROOT)]
datas += collect_data_files("docx")  # plantillas de python-docx que usa pdf2docx

hiddenimports = collect_submodules("ui")  # la interfaz se carga con importlib desde __main__
# Impresión (Ctrl+P): QtPrintSupport no está en `excludes` y se declara para que nunca se pierda.
hiddenimports += ["PySide6.QtPrintSupport"]

# Módulos que FolioPDF no usa: reducen tamaño y superficie (sin red ni navegador embebido).
excludes = [
    "tkinter",
    "unittest",
    "pydoc",
    "PySide6.QtNetwork",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.Qt3DCore",
    "PySide6.QtMultimedia",
    "PySide6.QtBluetooth",
    "PySide6.QtPositioning",
    "pymupdf4llm",
    "pymupdf_layout",
    "pymupdf.layout",  # modelos ONNX (~49 MB) que arrastra hook-pymupdf; el núcleo de PyMuPDF se queda
    "mypy",  # solo herramienta de desarrollo; ``mypy_extensions`` se deja por si algo lo importa
    "mypyc",
]

a = Analysis(  # noqa: F821
    [str(PACKAGING / "folio_launcher.py")],
    pathex=[str(SRC)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)


def _is_excluded_pymupdf_entry(entry: tuple[str, ...]) -> bool:
    """True si el destino u origen de una entrada ``(dest, src, ...)`` pasa por ``mupdf-devel``
    (cabeceras y bibliotecas de desarrollo) o por ``pymupdf/layout`` (modelos ONNX de diseño).
    Una carpeta ``layout`` que no cuelga directamente de ``pymupdf`` (Qt, etc.) no se toca."""
    for field in entry[:2]:
        parts = [part.lower() for part in PureWindowsPath(str(field)).parts]
        if "mupdf-devel" in parts:
            return True
        if any(pair == ("pymupdf", "layout") for pair in zip(parts, parts[1:])):
            return True
    return False


a.datas[:] = [entry for entry in a.datas if not _is_excluded_pymupdf_entry(entry)]
a.binaries[:] = [entry for entry in a.binaries if not _is_excluded_pymupdf_entry(entry)]
pyz = PYZ(a.pure)  # noqa: F821

gui = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    upx=False,
    disable_windowed_traceback=False,
    version=VERSION_GUI,
    icon=ICON,
)
cli = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=f"{APP_NAME}-cli",
    console=True,
    upx=False,
    version=VERSION_CLI,
    icon=ICON,
)
coll = COLLECT(  # noqa: F821
    gui,
    cli,
    a.binaries,
    a.datas,
    upx=False,
    name=APP_NAME,
)
