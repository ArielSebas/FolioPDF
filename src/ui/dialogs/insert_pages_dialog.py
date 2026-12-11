"""«Insertar páginas»: elegir dónde entran y qué se inserta (PDF, imágenes o capturas pegadas).

La lista mezcla PDF externos e imágenes en el orden exacto en que quedarán. Los PDF cifrados se
rechazan al añadirlos. Una captura pegada se guarda en un temporal efímero (``FileStorePort``) que
el diálogo borra si se quita de la lista o se cancela; si se acepta, pasa a ``scratch_temps`` y
quien recibe la elección lo limpia al terminar. Los límites se avisan en línea y se vuelven a
comprobar al aceptar: nada se bloquea al añadir para que se vea el motivo.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QUrl
from PySide6.QtGui import QGuiApplication, QImage, QImageWriter, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.ports.file_store import FileStorePort, PendingTemp
from application.ports.pdf_engine import PdfEnginePort, PdfInfo
from application.use_cases.insert_pages import InsertImageSource, InsertPdfSource, InsertSource
from domain.config import is_network_path
from domain.errors import (
    EncryptedInsertNotAllowedError,
    FolioError,
    InputUnreadableError,
    InvalidImageCountError,
    LimitExceededError,
    NoPagesSelectedError,
    PasswordProtectedError,
)
from domain.file_policy import LIMIT_KIND_SIZE, InputProblem, check_image_limits
from domain.insert_pages import InsertPlacement, build_insert_plan
from domain.page_range import format_page_selection, parse_page_ranges
from ui import strings_es
from ui.dialogs.insert_choice import InsertPagesChoice
from ui.validators import page_range_validator
from ui.widgets.page_picker_widget import PagePickerWidget

PDF_SUFFIX = ".pdf"
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"})
MIN_IMAGES = 1


class _Kind(StrEnum):
    PDF = "PDF"
    IMAGE = "IMAGE"


@dataclass
class _Entry:
    kind: _Kind
    path: Path
    name: str
    page_count: int
    pages: tuple[int, ...] | None = None
    """Solo PDF: páginas base 0 elegidas; ``None`` son todas."""
    temp: PendingTemp | None = None
    """Solo capturas pegadas: el temporal que contiene el PNG."""


class PdfPagesDialog(QDialog):
    """Qué páginas de un PDF externo se insertan: todas, un rango escrito o clics en miniaturas."""

    def __init__(
        self,
        name: str,
        page_count: int,
        pages: tuple[int, ...] | None = None,
        *,
        engine: PdfEnginePort | None = None,
        source: Path | None = None,
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.InsertPagesDialog
        self._count = page_count
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self.setWindowTitle(text.SELECT_PAGES_TITLE.format(name=name))
        self.setModal(True)
        self.setMinimumWidth(520)

        self.all_radio = QRadioButton(text.ALL_PAGES.format(count=page_count))
        self.custom_radio = QRadioButton(text.SOME_PAGES)
        group = QButtonGroup(self)
        group.addButton(self.all_radio)
        group.addButton(self.custom_radio)
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(text.RANGE_PLACEHOLDER)
        self.range_edit.setClearButtonEnabled(True)
        self.range_edit.setValidator(page_range_validator(self.range_edit))
        chosen = list(pages) if pages is not None else []
        if chosen:
            self.range_edit.setText(format_page_selection(chosen, page_count))
        self.page_picker = PagePickerWidget(page_count, engine, source, chosen)
        self.page_picker.bind_line_edit(self.range_edit)
        self.error_label = QLabel()
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)
        self.ok_button = QPushButton(strings_es.Dialogs.ACCEPT)
        self.ok_button.setObjectName("primaryButton")
        self.cancel_button = QPushButton(strings_es.Dialogs.CANCEL)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.ok_button)
        buttons.addWidget(self.cancel_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.all_radio)
        layout.addWidget(self.custom_radio)
        layout.addWidget(self.range_edit)
        layout.addWidget(self.page_picker, 1)
        layout.addWidget(self.error_label)
        layout.addLayout(buttons)

        (self.custom_radio if chosen else self.all_radio).setChecked(True)
        self.custom_radio.toggled.connect(self._refresh)
        self.range_edit.textChanged.connect(lambda _text: self.error_label.clear())
        self.page_picker.selection_changed.connect(self._on_picked)
        self.ok_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        self._refresh()

    def selected_pages(self) -> tuple[int, ...] | None:
        """Páginas base 0 en orden; ``None`` si van todas."""
        if self.all_radio.isChecked():
            return None
        pages = tuple(parse_page_ranges(self.range_edit.text(), self._count))
        return None if len(pages) == self._count else pages

    def accept(self) -> None:
        if self.custom_radio.isChecked():
            if not self.range_edit.text().strip():
                self.error_label.setText(strings_es.InsertPagesDialog.PAGES_EMPTY)
                return
            try:
                parse_page_ranges(self.range_edit.text(), self._count)
            except FolioError as error:
                self.error_label.setText(self._catalog.message_for(error))
                return
        self.error_label.clear()
        super().accept()

    def done(self, result: int) -> None:
        self.page_picker.shutdown()
        super().done(result)

    def _on_picked(self) -> None:
        if not self.custom_radio.isChecked():
            self.custom_radio.setChecked(True)

    def _refresh(self) -> None:
        custom = self.custom_radio.isChecked()
        self.range_edit.setEnabled(custom)
        self.page_picker.setEnabled(custom)


class InsertPagesDialog(QDialog):
    def __init__(
        self,
        total_pages: int,
        current_page: int = 1,
        *,
        max_pages: int,
        max_images: int,
        max_image_bytes: int,
        max_image_side_px: int,
        max_image_pixels: int,
        pdf_engine: PdfEnginePort,
        validate_pdf: Callable[[Path], PdfInfo],
        files: FileStorePort,
        catalog: MessageCatalog | None = None,
        pick_pdfs: Callable[[], list[Path]] | None = None,
        pick_images: Callable[[], list[Path]] | None = None,
        read_clipboard_mime: Callable[[], QMimeData | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if total_pages < 1:
            raise ValueError("total_pages debe ser al menos 1")
        text = strings_es.InsertPagesDialog
        self._total = total_pages
        self._max_pages = max_pages
        self._max_images = max_images
        self._max_image_bytes = max_image_bytes
        self._max_side = max_image_side_px
        self._max_pixels = max_image_pixels
        self._engine = pdf_engine
        self._validate_pdf = validate_pdf
        self._files = files
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._pick_pdfs = pick_pdfs if pick_pdfs is not None else self._default_pick_pdfs
        self._pick_images = pick_images if pick_images is not None else self._default_pick_images
        self._read_clipboard = (
            read_clipboard_mime if read_clipboard_mime is not None else _system_clipboard_mime
        )
        self._entries: list[_Entry] = []
        self._captures = 0
        self._choice: InsertPagesChoice | None = None
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumSize(640, 520)

        # Posición
        self.beginning_radio = QRadioButton(text.BEGINNING)
        self.before_radio = QRadioButton(text.BEFORE)
        self.after_radio = QRadioButton(text.AFTER)
        self.end_radio = QRadioButton(text.END)
        self._placements = {
            InsertPlacement.BEGINNING: self.beginning_radio,
            InsertPlacement.BEFORE_PAGE: self.before_radio,
            InsertPlacement.AFTER_PAGE: self.after_radio,
            InsertPlacement.END: self.end_radio,
        }
        self._group = QButtonGroup(self)
        for radio in self._placements.values():
            self._group.addButton(radio)
        self.end_radio.setChecked(True)
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, total_pages)
        self.page_spin.setValue(min(max(current_page, 1), total_pages))
        self.page_spin.setSuffix(text.PAGE_SPIN_SUFFIX.format(total=total_pages))
        self.page_spin.setToolTip(text.PAGE_SPIN_TOOLTIP)
        self.page_spin.setEnabled(False)

        # Contenido
        self.add_pdf_button = _button(text.ADD_PDF)
        self.add_images_button = _button(text.ADD_IMAGES)
        self.paste_button = _button(text.PASTE)
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_widget.setMinimumHeight(150)
        self.up_button = _button(text.UP)
        self.down_button = _button(text.DOWN)
        self.remove_button = _button(text.REMOVE)
        self.clear_button = _button(text.CLEAR)
        self.pages_button = _button(text.CHOOSE_PAGES)
        self.hint_label = QLabel(text.EMPTY_HINT)
        self.hint_label.setObjectName("hintText")
        self.hint_label.setWordWrap(True)
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        self.message_label = QLabel()
        self.message_label.setObjectName("errorText")
        self.message_label.setWordWrap(True)
        self.insert_button = QPushButton(text.INSERT)
        self.insert_button.setObjectName("primaryButton")
        self.cancel_button = QPushButton(strings_es.Dialogs.CANCEL)

        position = QHBoxLayout()
        position.addWidget(self.before_radio)
        position.addWidget(self.after_radio)
        position.addWidget(self.page_spin)
        position.addStretch(1)
        position_top = QHBoxLayout()
        position_top.addWidget(self.beginning_radio)
        position_top.addWidget(self.end_radio)
        position_top.addStretch(1)
        sources = QHBoxLayout()
        for button in (self.add_pdf_button, self.add_images_button, self.paste_button):
            sources.addWidget(button)
        sources.addStretch(1)
        moves = QHBoxLayout()
        for button in (
            self.pages_button,
            self.up_button,
            self.down_button,
            self.remove_button,
            self.clear_button,
        ):
            moves.addWidget(button)
        moves.addStretch(1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(self.insert_button)
        bottom.addWidget(self.cancel_button)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(text.POSITION_LABEL))
        layout.addLayout(position_top)
        layout.addLayout(position)
        layout.addWidget(QLabel(text.CONTENT_LABEL))
        layout.addLayout(sources)
        layout.addWidget(self.list_widget, 1)
        layout.addWidget(self.hint_label)
        layout.addLayout(moves)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.message_label)
        layout.addLayout(bottom)

        self._paste_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Paste), self)
        self._paste_shortcut.activated.connect(self._on_paste_shortcut)
        for radio in self._placements.values():
            radio.toggled.connect(self._on_position_changed)
        self.page_spin.valueChanged.connect(lambda _value: self._refresh())
        self.add_pdf_button.clicked.connect(self._on_add_pdf)
        self.add_images_button.clicked.connect(self._on_add_images)
        self.paste_button.clicked.connect(self._on_paste)
        self.up_button.clicked.connect(lambda: self._move(-1))
        self.down_button.clicked.connect(lambda: self._move(1))
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button.clicked.connect(self._clear)
        self.pages_button.clicked.connect(self._edit_selected_pages)
        self.list_widget.currentRowChanged.connect(lambda _row: self._update_buttons())
        self.list_widget.itemDoubleClicked.connect(self._on_double_click)
        self.insert_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        self._refresh()

    # -- resultado ------------------------------------------------------------------------------

    def choice(self) -> InsertPagesChoice | None:
        """La elección, solo si se aceptó el diálogo."""
        return self._choice

    def placement(self) -> InsertPlacement:
        for placement, radio in self._placements.items():
            if radio.isChecked():
                return placement
        return InsertPlacement.END

    def reference_page(self) -> int | None:
        """Página base 1 de «antes de» / «después de»; ``None`` en las otras dos posiciones."""
        if self.placement() in (InsertPlacement.BEFORE_PAGE, InsertPlacement.AFTER_PAGE):
            return int(self.page_spin.value())
        return None

    def accept(self) -> None:
        if not self._entries:
            self.message_label.setText(self._catalog.message_for(NoPagesSelectedError()))
            return
        problem = self._problem()
        if problem is not None:
            self.message_label.setText(self._catalog.message_for(problem))
            return
        items = tuple(self._source_of(entry) for entry in self._entries)
        temps = tuple(entry.temp for entry in self._entries if entry.temp is not None)
        self._choice = InsertPagesChoice(self.placement(), self.reference_page(), items, temps)
        super().accept()

    def done(self, result: int) -> None:
        if result != QDialog.DialogCode.Accepted.value:
            self._discard_all_temps()
            self._choice = None
        super().done(result)

    # -- añadir -------------------------------------------------------------------------------

    def _on_add_pdf(self) -> None:
        self._add_batch([(path, _Kind.PDF) for path in self._pick_pdfs()])

    def _on_add_images(self) -> None:
        self._add_batch([(path, _Kind.IMAGE) for path in self._pick_images()])

    def _add_batch(self, batch: list[tuple[Path, _Kind]]) -> None:
        errors: list[str] = []
        for path, kind in batch:
            error = self._add_pdf(path) if kind is _Kind.PDF else self._add_image_file(path)
            if error is not None:
                errors.append(self._catalog.message_for(error))
        self._refresh(select_last=True)
        if errors:
            self.message_label.setText("\n".join(errors))

    def _add_pdf(self, path: Path) -> FolioError | None:
        try:
            info = self._validate_pdf(path)
        except PasswordProtectedError:
            return EncryptedInsertNotAllowedError(path.name)
        except FolioError as error:
            return error
        if info.is_encrypted or info.uses_encryption:
            return EncryptedInsertNotAllowedError(path.name)
        self._entries.append(_Entry(_Kind.PDF, path, path.name, info.page_count))
        return None

    def _add_image_file(self, path: Path) -> FolioError | None:
        stat = self._files.stat_input(path)
        if not stat.exists:
            return InputUnreadableError(path.name, InputProblem.NOT_FOUND)
        if not stat.is_regular_file:
            return InputUnreadableError(path.name, InputProblem.NOT_A_FILE)
        if not stat.is_readable:
            return InputUnreadableError(path.name, InputProblem.NO_PERMISSION)
        if stat.size_bytes > self._max_image_bytes:
            return LimitExceededError(path.name, LIMIT_KIND_SIZE, self._max_image_bytes)
        self._entries.append(_Entry(_Kind.IMAGE, path, path.name, 1))
        return None

    # -- portapapeles -------------------------------------------------------------------------

    def _on_paste_shortcut(self) -> None:
        if isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox)):
            return  # Ctrl+V en un campo de texto pega texto, no una captura
        self._on_paste()

    def _on_paste(self) -> None:
        text = strings_es.InsertPagesDialog
        mime = self._read_clipboard()
        if mime is not None and mime.hasUrls():
            self._paste_urls(mime.urls())
        elif mime is not None and mime.hasImage():
            self._paste_image(mime)
        else:
            self.message_label.setText(text.CLIPBOARD_EMPTY)

    def _paste_urls(self, urls: list[QUrl]) -> None:
        text = strings_es.InsertPagesDialog
        errors: list[str] = []
        for url in urls:
            local = url.toLocalFile() if url.isLocalFile() else ""
            shown = Path(local).name if local else url.fileName() or url.toString()[:60]
            if not local:
                errors.append(text.CLIPBOARD_UNSUPPORTED.format(name=shown))
                continue
            if is_network_path(local):
                errors.append(text.CLIPBOARD_NETWORK.format(name=shown))
                continue
            path = Path(local)
            suffix = path.suffix.lower()
            error: FolioError | None
            if suffix == PDF_SUFFIX:
                error = self._add_pdf(path)
            elif suffix in IMAGE_SUFFIXES:
                error = self._add_image_file(path)
            else:
                errors.append(text.CLIPBOARD_UNSUPPORTED.format(name=shown))
                continue
            if error is not None:
                errors.append(self._catalog.message_for(error))
        self._refresh(select_last=True)
        if errors:
            self.message_label.setText("\n".join(errors))

    def _paste_image(self, mime: QMimeData) -> None:
        text = strings_es.InsertPagesDialog
        data = mime.imageData()
        image = (
            data
            if isinstance(data, QImage)
            else data.toImage() if isinstance(data, QPixmap) else QImage()
        )
        if image.isNull() or image.width() < 1 or image.height() < 1:
            self.message_label.setText(text.CLIPBOARD_BAD_IMAGE)
            return
        name = text.CAPTURE_LABEL.format(number=self._captures + 1)
        try:
            self._check_image(name, 0, image)  # antes de codificar nada
            encoded = _encode_png(image)
            if not encoded:
                self.message_label.setText(text.CLIPBOARD_BAD_IMAGE)
                return
            self._check_image(name, len(encoded), image)
        except FolioError as error:
            self.message_label.setText(self._catalog.message_for(error))
            return
        temp = self._files.make_scratch_temp(".png")
        try:
            temp.path.write_bytes(encoded)
        except OSError:
            temp.__exit__(None, None, None)
            self.message_label.setText(text.CLIPBOARD_WRITE_FAILED)
            return
        self._captures += 1
        self._entries.append(_Entry(_Kind.IMAGE, temp.path, name, 1, temp=temp))
        self._refresh(select_last=True)

    def _check_image(self, name: str, size_bytes: int, image: QImage) -> None:
        check_image_limits(
            name,
            size_bytes,
            image.width(),
            image.height(),
            max_image_bytes=self._max_image_bytes,
            max_side_px=self._max_side,
            max_pixels=self._max_pixels,
        )

    # -- lista --------------------------------------------------------------------------------

    def _move(self, step: int) -> None:
        row = self.list_widget.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < len(self._entries):
            return
        self._entries[row], self._entries[target] = self._entries[target], self._entries[row]
        self._refresh(select=target)

    def _remove_selected(self) -> None:
        row = self.list_widget.currentRow()
        if not 0 <= row < len(self._entries):
            return
        self._close_temp(self._entries.pop(row))
        self._refresh(select=min(row, len(self._entries) - 1))

    def _clear(self) -> None:
        self._discard_all_temps()
        self._entries.clear()
        self._refresh()

    def _on_double_click(self, item: QListWidgetItem) -> None:
        self._edit_pages(self.list_widget.row(item))

    def _edit_selected_pages(self) -> None:
        self._edit_pages(self.list_widget.currentRow())

    def _edit_pages(self, row: int) -> None:
        if not 0 <= row < len(self._entries) or self._entries[row].kind is not _Kind.PDF:
            return
        entry = self._entries[row]
        dialog = PdfPagesDialog(
            entry.name,
            entry.page_count,
            entry.pages,
            engine=self._engine,
            source=entry.path,
            catalog=self._catalog,
            parent=self,
        )
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                entry.pages = dialog.selected_pages()
        finally:
            dialog.deleteLater()
        self._refresh(select=row)

    def _close_temp(self, entry: _Entry) -> None:
        if entry.temp is not None:
            entry.temp.__exit__(None, None, None)
            entry.temp = None

    def _discard_all_temps(self) -> None:
        for entry in self._entries:
            self._close_temp(entry)

    # -- estado -------------------------------------------------------------------------------

    def _source_of(self, entry: _Entry) -> InsertSource:
        if entry.kind is _Kind.IMAGE:
            return InsertImageSource(entry.path)
        return InsertPdfSource(entry.path, pages=entry.pages)

    def _page_count_of(self, entry: _Entry) -> int:
        return entry.page_count if entry.pages is None else len(entry.pages)

    def _new_pages(self) -> int:
        return sum(self._page_count_of(entry) for entry in self._entries)

    def _images(self) -> int:
        return sum(entry.kind is _Kind.IMAGE for entry in self._entries)

    def _problem(self) -> FolioError | None:
        """Primer límite que se supera con la lista y la posición actuales."""
        images = self._images()
        if images > self._max_images:
            return InvalidImageCountError(images, MIN_IMAGES, self._max_images)
        new_pages = self._new_pages()
        if new_pages < 1:
            return None
        try:
            build_insert_plan(
                self.placement(),
                self._total,
                new_pages,
                reference_page=self.reference_page(),
                max_pages=self._max_pages,
            )
        except FolioError as error:
            return error
        return None

    def _row_text(self, entry: _Entry) -> str:
        text = strings_es.InsertPagesDialog
        if entry.kind is _Kind.IMAGE:
            kind, pages = text.KIND_IMAGE, text.PAGES_IMAGE
        elif entry.pages is None:
            kind, pages = text.KIND_PDF, text.PAGES_ALL.format(count=entry.page_count)
        else:
            kind = text.KIND_PDF
            pages = text.PAGES_SUBSET.format(
                range=format_page_selection(entry.pages, entry.page_count), count=len(entry.pages)
            )
        return text.ROW.format(name=entry.name, kind=kind, pages=pages)

    def _on_position_changed(self, _checked: bool) -> None:
        self.page_spin.setEnabled(
            self.before_radio.isChecked() or self.after_radio.isChecked()
        )
        self._refresh()

    def _refresh(self, *, select: int | None = None, select_last: bool = False) -> None:
        text = strings_es.InsertPagesDialog
        if select_last:
            select = len(self._entries) - 1
        was_blocked = self.list_widget.blockSignals(True)
        try:
            self.list_widget.clear()
            for entry in self._entries:
                self.list_widget.addItem(QListWidgetItem(self._row_text(entry)))
            if select is not None and 0 <= select < len(self._entries):
                self.list_widget.setCurrentRow(select)
        finally:
            self.list_widget.blockSignals(was_blocked)
        new_pages = self._new_pages()
        if new_pages < 1:
            self.summary_label.setText(text.SUMMARY_NONE)
        else:
            template = text.SUMMARY_ONE if new_pages == 1 else text.SUMMARY
            self.summary_label.setText(template.format(new=new_pages, total=self._total + new_pages))
        self.hint_label.setVisible(not self._entries)
        problem = self._problem()
        self.message_label.setText(self._catalog.message_for(problem) if problem is not None else "")
        self._update_buttons()

    def _update_buttons(self) -> None:
        row = self.list_widget.currentRow()
        count = len(self._entries)
        has_row = 0 <= row < count
        self.up_button.setEnabled(has_row and row > 0)
        self.down_button.setEnabled(has_row and row < count - 1)
        self.remove_button.setEnabled(has_row)
        self.clear_button.setEnabled(count > 0)
        self.pages_button.setEnabled(has_row and self._entries[row].kind is _Kind.PDF)
        self.insert_button.setEnabled(count > 0)

    # -- selectores del sistema -----------------------------------------------------------------

    def _default_pick_pdfs(self) -> list[Path]:
        text = strings_es.InsertPagesDialog
        names, _ = QFileDialog.getOpenFileNames(
            self, text.PICK_PDF_TITLE, "", text.PICK_PDF_FILTER
        )
        return [Path(name) for name in names]

    def _default_pick_images(self) -> list[Path]:
        text = strings_es.InsertPagesDialog
        names, _ = QFileDialog.getOpenFileNames(
            self, text.PICK_IMAGES_TITLE, "", text.PICK_IMAGES_FILTER
        )
        return [Path(name) for name in names]


def _button(tool: strings_es.ToolText) -> QPushButton:
    button = QPushButton(tool.label)
    button.setToolTip(tool.tooltip)
    return button


def _system_clipboard_mime() -> QMimeData | None:
    clipboard = QGuiApplication.clipboard()
    return clipboard.mimeData() if clipboard is not None else None


def _encode_png(image: QImage) -> bytes:
    """PNG en memoria; vacío si Qt no pudo codificarlo."""
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    QImageWriter(buffer, QByteArray(b"PNG")).write(image)
    buffer.close()
    return bytes(data.data())
