"""Panel de confirmación: resultado, ruta completa y acciones "Abrir archivo" / "Abrir carpeta"."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.ports.system import ShellOpenerPort
from application.use_cases.common import ResultNotice
from ui import strings_es

_OpenAction = Callable[[Path], None]
_SELECTABLE_BY_MOUSE = Qt.TextInteractionFlag.TextSelectableByMouse


class ConfirmationPanel(QFrame):
    """Un archivo: "Abrir archivo" y "Abrir carpeta". Dos o más: carpeta y "Abrir carpeta".

    Si el elemento ya no existe o Windows no puede abrirlo, muestra un Mensaje_Humano dentro
    del panel y el panel sigue visible con la ruta del resultado. Solo se oculta cuando la
    persona pulsa "×" (o al empezar otra operación).
    """

    dismissed = Signal()

    def __init__(
        self,
        opener: ShellOpenerPort,
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._opener = opener
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._outputs: tuple[Path, ...] = ()
        text = strings_es.Confirmation
        self.setObjectName("confirmationPanel")

        self.title_label = QLabel(text.SUCCESS)
        self.title_label.setObjectName("confirmationTitle")
        self.close_button = QToolButton()
        self.close_button.setObjectName("panelCloseButton")
        self.close_button.setText(text.CLOSE_SYMBOL)
        self.close_button.setToolTip(text.CLOSE_TOOLTIP)
        self.close_button.setAccessibleName(text.CLOSE_TOOLTIP)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setAutoRaise(True)
        self.summary_label = QLabel()
        self.summary_label.setObjectName("confirmationSummary")
        self.summary_label.setWordWrap(True)
        self.path_caption = QLabel()
        self.path_label = QLabel()
        self.path_label.setObjectName("confirmationPath")
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(
            self.path_label.textInteractionFlags() | _SELECTABLE_BY_MOUSE
        )
        self.notices_label = QLabel()
        self.notices_label.setWordWrap(True)
        # La copia sin contraseña va en un recuadro ámbar propio para que se note al instante.
        self.protection_box = QFrame(self)
        self.protection_box.setObjectName("protectionBanner")
        protection = QVBoxLayout(self.protection_box)
        protection.setContentsMargins(10, 8, 10, 8)
        self.protection_label = QLabel(self.protection_box)
        self.protection_label.setObjectName("protectionText")
        self.protection_label.setWordWrap(True)
        protection.addWidget(self.protection_label)
        self.protection_box.setVisible(False)
        self.message_label = QLabel()
        self.message_label.setObjectName("errorText")
        self.message_label.setWordWrap(True)
        self.open_file_button = QPushButton(text.OPEN_FILE.label)
        self.open_file_button.setToolTip(text.OPEN_FILE.tooltip)
        self.open_folder_button = QPushButton(text.OPEN_FOLDER.label)
        self.open_folder_button.setToolTip(text.OPEN_FOLDER.tooltip)

        buttons = QHBoxLayout()
        buttons.addWidget(self.open_file_button)
        buttons.addWidget(self.open_folder_button)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        header.addWidget(self.title_label, 1)
        header.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        layout.addLayout(header)
        for widget in (
            self.summary_label,
            self.path_caption,
            self.path_label,
            self.notices_label,
            self.protection_box,
            self.message_label,
        ):
            layout.addWidget(widget)
        layout.addLayout(buttons)

        self.open_file_button.clicked.connect(self.open_file)
        self.open_folder_button.clicked.connect(self.open_folder)
        self.close_button.clicked.connect(self.dismiss)
        self.hide()

    # -- contenido ---------------------------------------------------------------------------

    @property
    def outputs(self) -> tuple[Path, ...]:
        return self._outputs

    @property
    def folder(self) -> Path | None:
        """Carpeta que contiene el resultado (la del primer archivo)."""
        return self._outputs[0].parent if self._outputs else None

    def show_result(
        self,
        outputs: Sequence[Path],
        notices: Sequence[ResultNotice] = (),
        summary: str | None = None,
    ) -> None:
        """Muestra el panel con el resultado: ruta completa del archivo, o de la carpeta si
        se crearon varios (req. 16.1, 16.2, 16.5). ``summary`` (opcional) es un texto breve
        sobre lo ocurrido, por ejemplo el ahorro al comprimir."""
        if not outputs:
            return
        text = strings_es.Confirmation
        self._outputs = tuple(outputs)
        single = len(self._outputs) == 1
        self.open_file_button.setVisible(single)
        self.open_file_button.setEnabled(single)
        self.open_folder_button.setEnabled(True)
        if single:
            self.summary_label.setText(summary or "")
            self.path_caption.setText(text.PATH_LABEL)
            self.path_label.setText(str(self._outputs[0]))
        else:
            self.summary_label.setText(text.FILES_COUNT.format(count=len(self._outputs)))
            self.path_caption.setText(text.FOLDER_LABEL)
            self.path_label.setText(str(self._outputs[0].parent))
        self.summary_label.setVisible(bool(summary) if single else True)
        plain = [n for n in notices if n is not ResultNotice.PROTECTION_NOT_KEPT]
        self.notices_label.setText("\n".join(self._catalog.notice_message(n) for n in plain))
        self.notices_label.setVisible(bool(plain))
        kept_out = ResultNotice.PROTECTION_NOT_KEPT in notices
        self.protection_label.setText(
            self._catalog.notice_message(ResultNotice.PROTECTION_NOT_KEPT) if kept_out else ""
        )
        self.protection_box.setVisible(kept_out)
        self.message_label.clear()
        self.show()

    # -- acciones -----------------------------------------------------------------------------

    def dismiss(self) -> None:
        """Oculta el panel a petición de la persona."""
        self.hide()
        self.dismissed.emit()

    def open_file(self) -> bool:
        """Abre el resultado con su aplicación predeterminada (solo con un archivo)."""
        if len(self._outputs) != 1:
            return False
        return self._run(self._outputs[0], self._opener.open_path)

    def open_folder(self) -> bool:
        """Abre el Explorador; con un solo archivo lo deja seleccionado (req. 16.4)."""
        folder = self.folder
        if folder is None:
            return False
        if len(self._outputs) == 1 and self._outputs[0].exists():
            return self._run(self._outputs[0], self._opener.reveal_in_folder)
        return self._run(folder, self._opener.open_path)

    def _run(self, target: Path, action: _OpenAction) -> bool:
        if not target.exists():
            self.message_label.setText(strings_es.Confirmation.MISSING)
            return False
        try:
            action(target)
        except FileNotFoundError:
            self.message_label.setText(strings_es.Confirmation.MISSING)
            return False
        except OSError:
            self.message_label.setText(strings_es.Confirmation.CANNOT_OPEN)
            return False
        self.message_label.clear()
        return True
