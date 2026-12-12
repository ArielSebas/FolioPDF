"""Punto de entrada de la interfaz: ``run(container, paths)`` (contrato de ``folio_app``)."""
from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from PySide6.QtWidgets import QApplication

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.feedback import FeedbackPort
from application.ports.file_store import FileStorePort
from application.ports.page_cache import PageCachePort
from application.ports.pdf_engine import PdfEnginePort
from application.ports.system import UrlOpenerPort
from application.ports.theme import AppearanceStorePort, SystemThemePort
from application.use_cases.estimate_compression import (
    EstimatePdfCompressionUseCase,
    FindTargetStrengthUseCase,
)
from application.use_cases.find_moved_file import FindMovedFile
from application.use_cases.recent_files import RecentFiles
from application.use_cases.send_feedback import CopyFeedback, SendFeedback
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.feedback import is_valid_email
from domain.theme import ThemeTokens, resolve_theme_tokens
from ui.adapters.qt_clipboard import QtClipboard
from ui.adapters.qt_shell_opener import QtShellOpener
from ui.gc_guard import MainThreadGarbageCollector
from ui.main_window import MainWindow
from ui.operation_controller import Dialogs, FeedbackServices, OperationController, UseCases
from ui.qt_dialogs import QtDialogs
from ui.app_icon import load_app_icon
from ui.styles.loader import apply_theme
from ui.styles.theme_controller import ThemeController
from ui.windows_titlebar import TitleBarThemeFilter, install_title_bar_theme
from ui.windows_theme_watcher import install_theme_watcher
from ui.workers.estimate_runner import wait_for_detached_runners
from ui.workers.qt_operation_runner import QtOperationRunner

EXIT_OK = 0


class UiContainer(UseCases, Protocol):
    """Lo que la interfaz necesita de la composición (``folio_app.bootstrap.AppContainer``).

    Se declara aquí para que ``ui`` no dependa de ``folio_app`` ni de ``infrastructure``.
    """

    @property
    def config(self) -> AppConfig: ...
    @property
    def app_version(self) -> str: ...
    @property
    def pdf_engine(self) -> PdfEnginePort: ...
    @property
    def page_cache(self) -> PageCachePort: ...
    @property
    def files(self) -> FileStorePort: ...
    @property
    def feedback(self) -> FeedbackPort: ...
    @property
    def url_opener(self) -> UrlOpenerPort: ...
    @property
    def system_theme(self) -> SystemThemePort: ...
    @property
    def appearance_store(self) -> AppearanceStorePort: ...
    @property
    def estimate_compression(self) -> EstimatePdfCompressionUseCase: ...
    @property
    def find_target_strength(self) -> FindTargetStrengthUseCase: ...
    @property
    def validate_input(self) -> ValidateInputFile: ...
    @property
    def recent_files(self) -> RecentFiles: ...
    @property
    def find_moved_file(self) -> FindMovedFile: ...


def build_main_window(
    container: UiContainer,
    dialogs: Dialogs | None = None,
    *,
    theme_controller: ThemeController | None = None,
) -> tuple[MainWindow, OperationController]:
    """Crea la ventana y el controlador con todo el cableado. No muestra nada ni entra en el
    bucle de eventos (así se puede probar con una ``QApplication`` sin pantalla)."""
    config = container.config
    catalog = MessageCatalog()
    window = MainWindow(
        config.zoom,
        validate_pdf=lambda path: container.validate_input.execute(path),
        catalog=catalog,
        pdf_engine=container.pdf_engine,
        page_cache=container.page_cache,
        render_buffer=config.render_buffer_pages,
        thumb_buffer=config.thumb_buffer,
        shell_opener=QtShellOpener(),
        app_version=container.app_version,
        open_url=container.url_opener.open_url,
        recent_files=container.recent_files,
        find_moved_file=container.find_moved_file,
        authenticate_pdf=container.pdf_engine.authenticate,
        forget_password=container.pdf_engine.forget_password,
        theme_controller=theme_controller,
    )
    runner = QtOperationRunner(
        OperationRegistry(), catalog, shutdown_wait_s=config.shutdown_wait_s, parent=window
    )
    feedback = FeedbackServices(
        send=SendFeedback(container.feedback),
        copy=CopyFeedback(QtClipboard()),
        app_version=container.app_version,
        mail_configured=is_valid_email(config.developer_email),
        github_issues=not is_valid_email(config.developer_email),
    )
    chosen_dialogs = (
        dialogs
        if dialogs is not None
        else QtDialogs(
            window,
            catalog,
            max_image_side_px=config.max_image_side_px,
            max_images=config.max_images,
            pdf_engine=container.pdf_engine,
            selected_pages=window.selected_thumbnail_pages,
            document_path=lambda: window.document_path,
            estimate_compression=container.estimate_compression,
            find_target_strength=container.find_target_strength,
            max_pages=config.max_pages,
            max_image_bytes=config.max_image_bytes,
            max_image_pixels=config.max_image_pixels,
            validate_pdf=container.validate_input.execute,
            files=container.files,
        )
    )
    controller = OperationController(
        window,
        runner,
        container,
        container.files,
        feedback,
        chosen_dialogs,
        max_image_side_px=config.max_image_side_px,
        catalog=catalog,
    )
    window.bind_operations(controller)
    return window, controller


def resolve_container_theme(container: UiContainer) -> ThemeTokens:
    """Tokens del tema según la preferencia guardada y la apariencia actual de Windows."""
    return resolve_theme_tokens(
        container.config.appearance, container.system_theme.read_system_appearance()
    )


def apply_theme_and_title_bar(app: QApplication, tokens: ThemeTokens) -> TitleBarThemeFilter:
    """Aplica el tema a la aplicación e instala el filtro de barra de título con esos tokens."""
    apply_theme(app, tokens=tokens)
    return install_title_bar_theme(
        app,
        dark=tokens.resolved_theme == "dark",
        caption_hex=tokens.titlebar_bg,
        text_hex=tokens.titlebar_text,
    )


def setup_theme(app: QApplication, container: UiContainer) -> ThemeController:
    """Aplica el tema inicial y devuelve el controlador que lo cambia en vivo.

    El controlador es hijo de ``app`` y conserva el filtro de la barra de título. La ventana
    de Apariencia lo recibe de aquí, sin rehacer ``run``.
    """
    tokens = resolve_container_theme(container)
    title_filter = apply_theme_and_title_bar(app, tokens)
    controller = ThemeController(
        app,
        container.system_theme,
        container.appearance_store,
        container.config.appearance,
        tokens=tokens,
        title_filter=title_filter,
    )
    install_theme_watcher(app, controller)  # solo en Windows real: sigue los cambios del sistema
    return controller


def run(container: UiContainer, paths: Sequence[Path]) -> int:
    """Abre la ventana principal. ``paths`` son los PDF recibidos al iniciar (asociación
    ``.pdf``): se abre el primero que sea válido."""
    app = QApplication.instance() or QApplication(sys.argv[:1])
    theme_controller: ThemeController | None = None
    if isinstance(app, QApplication):
        theme_controller = setup_theme(app, container)
        app.setWindowIcon(load_app_icon())  # ventanas y diálogos heredan el ícono
    # La recolección de ciclos de Python solo se ejecuta en el hilo de la interfaz.
    collector = MainThreadGarbageCollector(parent=app)
    collector.start()
    try:
        window, _controller = build_main_window(container, theme_controller=theme_controller)
        # Solo la aplicación real pregunta al cerrar con trabajo pendiente (las pruebas no).
        window.set_close_confirmer(QtDialogs(window).confirm_close)
        window.show()
        for path in paths:
            if window.open_pdf(path):
                break
        return app.exec()
    finally:
        collector.stop()
        wait_for_detached_runners()  # cálculos de peso que seguían terminando tras cerrar un diálogo
