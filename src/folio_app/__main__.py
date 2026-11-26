"""Punto de entrada: ``python -m folio_app [--version] [--config RUTA] [--check] [PDF ...]``.

- ``--version`` imprime el nombre y la versión.
- ``--check`` carga la configuración, comprueba el OCR e imprime el resultado sin abrir
  ninguna ventana. Termina con 0 si la configuración no tiene problemas (el OCR es opcional).
- Sin opciones (o con rutas de PDF, como las que pasa la asociación ``.pdf`` del instalador)
  arranca la aplicación: limpia los temporales huérfanos en segundo plano y delega en la
  interfaz gráfica (``ui.app.run(container, paths)``). Mientras la interfaz no exista,
  termina con un mensaje claro.
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import sys
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING
from pathlib import Path
from typing import TextIO

from application.ports.ocr_engine import OcrUnavailableReason
from folio_app import APP_NAME, __version__

if TYPE_CHECKING:  # la composición carga PyMuPDF y demás: solo se importa si hace falta
    from folio_app.bootstrap import AppContainer

UI_MODULE = "ui.app"

EXIT_OK = 0
EXIT_CONFIG_ISSUES = 1
EXIT_NO_UI = 3

_OCR_REASONS: dict[OcrUnavailableReason, str] = {
    OcrUnavailableReason.NOT_INSTALLED: "Tesseract no está instalado o la ruta no es correcta",
    OcrUnavailableReason.LANGUAGE_MISSING: "faltan los idiomas español (spa) o inglés (eng)",
    OcrUnavailableReason.CHECK_TIMEOUT: "Tesseract no respondió a tiempo",
    OcrUnavailableReason.CHECK_FAILED: "Tesseract no se pudo ejecutar",
}

ContainerFactory = Callable[[Path | None], "AppContainer"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m folio_app",
        description=f"{APP_NAME}: visor y herramientas PDF 100 % locales.",
    )
    parser.add_argument("--version", action="store_true", help="muestra la versión y termina")
    parser.add_argument("--config", type=Path, metavar="RUTA", help="usa este archivo de configuración")
    parser.add_argument(
        "--check", action="store_true", help="comprueba la configuración y el OCR sin abrir ventana"
    )
    parser.add_argument(
        "paths", nargs="*", type=Path, metavar="PDF", help="PDF que se abrirá al iniciar"
    )
    return parser


def run_check(container: "AppContainer", out: TextIO) -> int:
    config = container.config
    print(f"{APP_NAME} {__version__}: comprobación", file=out)
    print(f"Configuración: {container.config_path}", file=out)
    if container.loaded_config_files:
        for path in container.loaded_config_files:
            print(f"  leída: {path}", file=out)
    else:
        print("  no hay archivo; se usan los valores por defecto", file=out)
    for issue in container.config_issues:
        where = f"campo «{issue.field}»" if issue.field else "archivo"
        print(f"  AVISO ({Path(issue.source).name or 'configuración'}, {where}): {issue.reason}", file=out)
    print(f"Datos locales: {container.data_dir}", file=out)
    mail = "configurado" if config.developer_email else "no configurado"
    print(f"Envío de sugerencias por correo: {mail}", file=out)  # nunca se imprime la dirección
    availability = container.ocr_engine.check_availability(config.ocr_check_timeout_s)
    if availability.available:
        print(f"OCR: disponible ({config.tesseract_path})", file=out)
    else:
        reason = _OCR_REASONS.get(availability.reason, "no disponible") if availability.reason else "no disponible"
        print(f"OCR: no disponible: {reason}. Las demás funciones siguen disponibles.", file=out)
    return EXIT_CONFIG_ISSUES if container.config_issues else EXIT_OK


def run_app(container: "AppContainer", out: TextIO, paths: Sequence[Path] = ()) -> int:
    """``paths`` son los PDF recibidos al abrir con doble clic (asociación ``.pdf``)."""
    # Primero se anuncia esta instancia: otra que arranque después no limpiará nuestros temporales.
    container.instance_lock.register()
    try:
        return _run_registered(container, out, paths)
    finally:
        container.instance_lock.release()


def _run_registered(container: "AppContainer", out: TextIO, paths: Sequence[Path]) -> int:
    from folio_app.bootstrap import start_orphan_cleanup

    cleanup = start_orphan_cleanup(container)
    if _missing(UI_MODULE):
        print(
            f"{APP_NAME} {__version__}: la interfaz gráfica todavía no está disponible en esta "
            "versión. Usa --check para comprobar la instalación.",
            file=out,
        )
        cleanup.wait(container.config.orphan_cleanup_budget_s)
        return EXIT_NO_UI
    module = importlib.import_module(UI_MODULE)
    result: int = module.run(container, list(paths))
    return result


def _missing(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is None
    except ModuleNotFoundError:
        return True


def main(
    argv: Sequence[str] | None = None,
    *,
    out: TextIO | None = None,
    factory: ContainerFactory | None = None,
) -> int:
    stream = out if out is not None else sys.stdout
    args = _parser().parse_args(argv)
    if args.version:
        print(f"{APP_NAME} {__version__}", file=stream)
        return EXIT_OK
    if factory is None:
        from folio_app.bootstrap import build_container

        factory = build_container
    container = factory(args.config)
    if args.check:
        return run_check(container, stream)
    return run_app(container, stream, args.paths)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
