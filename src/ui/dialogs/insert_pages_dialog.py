"""«Insertar páginas»: elegir qué se inserta (PDF, imágenes o capturas pegadas) y dónde.

La lista son tarjetas con miniatura real, en el orden exacto en que se insertarán. Cada tarjeta
lleva su propia posición («Al principio», «Antes de pág. 3»…): al elegir una, el selector de
arriba muestra la suya y cambiarlo la cambia; «Aplicar a todos» copia la posición a todas. Se
añade con los botones, arrastrando archivos desde el Explorador o pegando (Ctrl+V), y se reordena
arrastrando las tarjetas. Los PDF cifrados se rechazan al añadirlos.

Una captura pegada se guarda en un temporal efímero (``FileStorePort``) que el diálogo borra si
se quita de la lista o se cancela; si se acepta, pasa a ``scratch_temps`` y quien recibe la
elección lo limpia al terminar. Los límites se avisan en línea y se vuelven a comprobar al
aceptar: nada se bloquea al añadir para que se vea el motivo.

Las miniaturas se preparan en hilos secundarios (``QImage``) y el ``QPixmap`` y el icono se crean
siempre en el hilo de la interfaz.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QMimeData,
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QRectF,
    QSize,
    Qt,
    QThreadPool,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QGuiApplication,
    QIcon,
    QImage,
    QImageWriter,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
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
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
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
from domain.insert_pages import InsertPlacement, build_multi_insert_plan
from domain.page_range import format_page_selection, parse_page_ranges
from ui import strings_es
from ui.dialogs.insert_choice import InsertPagesChoice
from ui.styles.loader import current_tokens, is_theme_change
from ui.validators import page_range_validator
from ui.widgets.image_list_widget import THUMBNAIL_SIZE, _Generation, load_thumbnail
from ui.widgets.page_picker_widget import PagePickerWidget
from ui.widgets.reorderable_file_list import PATH_ROLE, CardStyle, ReorderableFileList
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

PDF_SUFFIX: Final = ".pdf"
IMAGE_SUFFIXES: Final = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"})
MIN_IMAGES: Final = 1
THUMB_SIZE: Final = THUMBNAIL_SIZE
CARD_WIDTH: Final = 150
CARD_HEIGHT: Final = 188
CARD_STYLE: Final = CardStyle(width=CARD_WIDTH, height=CARD_HEIGHT, icon=THUMB_SIZE, wrapping=True)
THUMBNAIL_THREADS: Final = 2
_ID_ROLE: Final = Qt.ItemDataRole.UserRole + 1
_PAGES_ROLE: Final = Qt.ItemDataRole.UserRole + 2
_POSITION_ROLE: Final = Qt.ItemDataRole.UserRole + 3
_NO_REFERENCE: Final = (InsertPlacement.BEGINNING, InsertPlacement.END)


class _Kind(StrEnum):
    PDF = "PDF"
    IMAGE = "IMAGE"


@dataclass
class _Entry:
    entry_id: int
    kind: _Kind
    path: Path
    name: str
    page_count: int
    placement: InsertPlacement
    reference_page: int | None
    pages: tuple[int, ...] | None = None
    """Solo PDF: páginas base 0 elegidas; ``None`` son todas."""
    temp: PendingTemp | None = None
    """Solo capturas pegadas: el temporal que contiene el PNG."""
    thumb_key: tuple[str, int] | None = None
    """Qué miniatura se pidió o está puesta: (ruta, página base 0)."""

    @property
    def first_page(self) -> int:
        return self.pages[0] if self.pages else 0


def _placeholder_icon() -> QIcon:
    pixmap = QPixmap(THUMB_SIZE)
    pixmap.fill(QColor(current_tokens().surface_hover))
    return QIcon(pixmap)


class _CardDelegate(QStyledItemDelegate):
    """Tarjeta: miniatura, número de orden, nombre, páginas y posición de inserción."""

    def sizeHint(
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        return QSize(CARD_WIDTH, CARD_HEIGHT)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        tokens = current_tokens()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect: QRect = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.setPen(QPen(QColor(tokens.accent if selected else tokens.border), 2 if selected else 1))
        painter.setBrush(QColor(tokens.ribbon_bg if hovered and not selected else tokens.surface))
        painter.drawRoundedRect(QRectF(rect), 6, 6)

        icon = index.data(Qt.ItemDataRole.DecorationRole)
        thumb_area = QRect(rect.left() + 6, rect.top() + 6, rect.width() - 12, THUMB_SIZE.height())
        if isinstance(icon, QIcon) and not icon.isNull():
            pixmap = icon.pixmap(THUMB_SIZE)
            target = pixmap.size()
            target.scale(thumb_area.size(), Qt.AspectRatioMode.KeepAspectRatio)
            x = thumb_area.left() + (thumb_area.width() - target.width()) // 2
            y = thumb_area.top() + (thumb_area.height() - target.height()) // 2
            painter.drawPixmap(QRect(x, y, target.width(), target.height()), pixmap)

        number = str(index.row() + 1)
        badge = QRect(rect.left() + 5, rect.top() + 5, max(20, 10 + 7 * len(number)), 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.accent))
        painter.drawRoundedRect(QRectF(badge), 10, 10)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(tokens.on_accent))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, number)

        metrics = option.fontMetrics
        line = metrics.height() + 2
        left, width = rect.left() + 6, rect.width() - 12
        top = thumb_area.bottom() + 6
        painter.setPen(QColor(tokens.accent if selected else tokens.text_primary))
        name = metrics.elidedText(str(index.data(Qt.ItemDataRole.DisplayRole) or ""), Qt.TextElideMode.ElideMiddle, width)
        painter.drawText(QRect(left, top, width, line), Qt.AlignmentFlag.AlignCenter, name)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(tokens.text_secondary))
        for step, role in enumerate((_PAGES_ROLE, _POSITION_ROLE), start=1):
            text = metrics.elidedText(str(index.data(role) or ""), Qt.TextElideMode.ElideRight, width)
            painter.drawText(
                QRect(left, top + step * line, width, line), Qt.AlignmentFlag.AlignCenter, text
            )
        painter.restore()


class _EntryList(ReorderableFileList):
    """Tarjetas reordenables (arrastrando) que además aceptan archivos soltados desde el Explorador."""

    urls_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(IMAGE_SUFFIXES | {PDF_SUFFIX}, 1, 10_000, parent, cards=CARD_STYLE)
        self.setItemDelegate(_CardDelegate(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.source() is self:
            super().dropEvent(event)  # reordenar tarjetas
            return
        mime = event.mimeData()
        if mime.hasUrls():
            event.acceptProposedAction()
            self.urls_dropped.emit(mime.urls())
        else:
            event.ignore()


class PdfPagesDialog(QDialog):
    """Qué páginas de un PDF externo se insertan: todas, un rango escrito o clics en miniaturas.

    El selector de miniaturas y el campo de rango siempre se pueden usar: tocar cualquiera pasa
    solo a «Solo estas páginas».
    """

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
        self.range_edit.textEdited.connect(self._on_picked)
        self.range_edit.textChanged.connect(lambda _text: self.error_label.clear())
        self.page_picker.selection_changed.connect(self._on_picked)
        self.ok_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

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

    def _on_picked(self, *_: object) -> None:
        if not self.custom_radio.isChecked():
            self.custom_radio.setChecked(True)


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
        self._next_id = 1
        self._captures = 0
        self._choice: InsertPagesChoice | None = None
        self._syncing = False
        self._icons: dict[int, QIcon] = {}
        self._placeholder = _placeholder_icon()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(THUMBNAIL_THREADS)
        self._dispatcher = UiDispatcher(parent=self)
        self._generation = _Generation()
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setAcceptDrops(True)
        self.setMinimumSize(720, 640)

        # Posición de la tarjeta elegida (o la que recibirán las nuevas)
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
        self.apply_all_button = _button(text.APPLY_ALL)
        self.apply_all_button.setEnabled(False)

        # Contenido
        self.add_pdf_button = _button(text.ADD_PDF)
        self.add_images_button = _button(text.ADD_IMAGES)
        self.paste_button = _button(text.PASTE)
        self.list_widget = _EntryList()
        self.list_widget.setMinimumHeight(230)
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
        position.addWidget(self.apply_all_button)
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
        for placement, radio in self._placements.items():
            radio.toggled.connect(
                lambda checked, placement=placement: self._on_radio(placement, checked)
            )
        self.page_spin.valueChanged.connect(self._on_spin_changed)
        self.apply_all_button.clicked.connect(self._apply_to_all)
        self.add_pdf_button.clicked.connect(self._on_add_pdf)
        self.add_images_button.clicked.connect(self._on_add_images)
        self.paste_button.clicked.connect(self._on_paste)
        self.up_button.clicked.connect(lambda: self._move(-1))
        self.down_button.clicked.connect(lambda: self._move(1))
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button.clicked.connect(self._clear)
        self.pages_button.clicked.connect(self._edit_selected_pages)
        self.list_widget.currentRowChanged.connect(lambda _row: self._on_selection_changed())
        self.list_widget.itemSelectionChanged.connect(self._on_selection_changed)
        self.list_widget.itemDoubleClicked.connect(self._on_double_click)
        self.list_widget.order_changed.connect(self._on_list_changed)
        self.list_widget.urls_dropped.connect(self._add_urls)
        self.insert_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        self._refresh()

    # -- resultado ------------------------------------------------------------------------------

    def choice(self) -> InsertPagesChoice | None:
        """La elección, solo si se aceptó el diálogo."""
        return self._choice

    def placement(self) -> InsertPlacement:
        """Posición que muestra el selector (la de la tarjeta elegida, o la de las nuevas)."""
        for placement, radio in self._placements.items():
            if radio.isChecked():
                return placement
        return InsertPlacement.END

    def reference_page(self) -> int | None:
        """Página base 1 de «antes de» / «después de»; ``None`` en las otras dos posiciones."""
        if self.placement() in _NO_REFERENCE:
            return None
        return int(self.page_spin.value())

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
        self._generation.bump()  # lo que aún no empezó, no se calcula
        self.wait_for_thumbnails()
        super().done(result)

    # -- miniaturas -------------------------------------------------------------------------------

    def wait_for_thumbnails(self, timeout_ms: int = 5000) -> bool:
        """Espera a las miniaturas en curso y las aplica (pruebas y cierre)."""
        finished = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return finished

    def loaded_thumbnails(self) -> int:
        return len(self._icons)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event):
            self._placeholder = _placeholder_icon()  # sigue los colores del tema
            self._refresh(select_id=self._selected_id())

    def _request_thumbnail(self, entry: _Entry) -> None:
        key = (str(entry.path), entry.first_page)
        if entry.thumb_key == key:
            return
        entry.thumb_key = key
        generation = self._generation.value
        counter = self._generation
        dispatcher = self._dispatcher
        entry_id, kind, path, page = entry.entry_id, entry.kind, entry.path, entry.first_page

        def work() -> None:
            if counter.value != generation:
                return
            image = self._load_image(kind, path, page)
            dispatcher.post(lambda: self._apply_thumbnail(generation, entry_id, key, image))

        dispatcher.begin()
        self._pool.start(DispatchedTask(work, dispatcher))

    def _load_image(self, kind: _Kind, path: Path, page: int) -> QImage | None:
        """Se ejecuta en un hilo secundario: solo ``QImage``, nunca ``QPixmap`` ni ``QIcon``."""
        try:
            if kind is _Kind.IMAGE:
                return load_thumbnail(path, THUMB_SIZE)
            with self._engine.open(path) as doc:
                width_pt, height_pt = self._engine.page_size_pt(doc, page)
                if width_pt <= 0 or height_pt <= 0:
                    return None
                scale = min(THUMB_SIZE.width() / width_pt, THUMB_SIZE.height() / height_pt)
                rendered = self._engine.render_page(doc, page, max(1, round(scale * 10_000)))
            image = QImage(
                rendered.pixels,
                rendered.width_px,
                rendered.height_px,
                rendered.width_px * 3,
                QImage.Format.Format_RGB888,
            ).copy()  # copia: ``pixels`` es memoria temporal
            return image.scaled(
                THUMB_SIZE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        except Exception:
            return None  # sin miniatura se queda el marcador

    def _apply_thumbnail(
        self, generation: int, entry_id: int, key: tuple[str, int], image: QImage | None
    ) -> None:
        """Hilo de la interfaz: aquí sí se crean el ``QPixmap`` y el icono."""
        if generation != self._generation.value or image is None or image.isNull():
            return
        entry = next((e for e in self._entries if e.entry_id == entry_id), None)
        if entry is None or entry.thumb_key != key:
            return  # la tarjeta ya no existe o pidió otra página
        icon = QIcon(QPixmap.fromImage(image))
        self._icons[entry_id] = icon
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row)
            if item.data(_ID_ROLE) == entry_id:
                item.setIcon(icon)
        self.list_widget.viewport().update()

    # -- añadir -------------------------------------------------------------------------------

    def _new_entry(self, kind: _Kind, path: Path, name: str, page_count: int) -> _Entry:
        entry = _Entry(
            self._next_id, kind, path, name, page_count, self.placement(), self.reference_page()
        )
        self._next_id += 1
        self._entries.append(entry)
        return entry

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
        self._new_entry(_Kind.PDF, path, path.name, info.page_count)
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
        self._new_entry(_Kind.IMAGE, path, path.name, 1)
        return None

    def _add_urls(self, urls: Sequence[QUrl]) -> None:
        """Archivos copiados o soltados desde el Explorador: solo locales, PDF o imágenes."""
        text = strings_es.InsertPagesDialog
        errors: list[str] = []
        for url in urls:
            local = url.toLocalFile() if url.isLocalFile() else ""
            shown = Path(local).name if local else url.fileName() or url.toString()[:60]
            if not local:
                errors.append(text.UNSUPPORTED_FILE.format(name=shown))
                continue
            if is_network_path(local):
                errors.append(text.NETWORK_FILE.format(name=shown))
                continue
            path = Path(local)
            suffix = path.suffix.lower()
            error: FolioError | None
            if suffix == PDF_SUFFIX:
                error = self._add_pdf(path)
            elif suffix in IMAGE_SUFFIXES:
                error = self._add_image_file(path)
            else:
                errors.append(text.UNSUPPORTED_FILE.format(name=shown))
                continue
            if error is not None:
                errors.append(self._catalog.message_for(error))
        self._refresh(select_last=True)
        if errors:
            self.message_label.setText("\n".join(errors))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        mime = event.mimeData()
        if mime.hasUrls():
            event.acceptProposedAction()
            self._add_urls(mime.urls())
        else:
            event.ignore()

    # -- portapapeles -------------------------------------------------------------------------

    def _on_paste_shortcut(self) -> None:
        if isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox)):
            return  # Ctrl+V en un campo de texto pega texto, no una captura
        self._on_paste()

    def _on_paste(self) -> None:
        text = strings_es.InsertPagesDialog
        mime = self._read_clipboard()
        if mime is not None and mime.hasUrls():
            self._add_urls(mime.urls())
        elif mime is not None and mime.hasImage():
            self._paste_image(mime)
        else:
            self.message_label.setText(text.CLIPBOARD_EMPTY)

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
        entry = self._new_entry(_Kind.IMAGE, temp.path, name, 1)
        entry.temp = temp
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

    def _selected_id(self) -> int | None:
        item = self.list_widget.currentItem()
        return int(item.data(_ID_ROLE)) if item is not None else None

    def _selected_entry(self) -> _Entry | None:
        selected = self._selected_id()
        return next((e for e in self._entries if e.entry_id == selected), None)

    def _move(self, step: int) -> None:
        row = self.list_widget.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < len(self._entries):
            return
        moved = self._entries[row].entry_id
        self._entries[row], self._entries[target] = self._entries[target], self._entries[row]
        self._refresh(select_id=moved)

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

    def _on_list_changed(self) -> None:
        """Se reordenó arrastrando (o se quitó con Supr): ``_entries`` sigue a las tarjetas."""
        by_id = {entry.entry_id: entry for entry in self._entries}
        ids = [int(self.list_widget.item(row).data(_ID_ROLE)) for row in range(self.list_widget.count())]
        for entry_id, entry in by_id.items():
            if entry_id not in ids:
                self._close_temp(entry)
        self._entries = [by_id[entry_id] for entry_id in ids if entry_id in by_id]
        if len(self._entries) != len(by_id):
            self._refresh(select_id=self._selected_id())
        else:
            self._update_status()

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
        self._refresh(select_id=entry.entry_id)

    def _close_temp(self, entry: _Entry) -> None:
        if entry.temp is not None:
            entry.temp.__exit__(None, None, None)
            entry.temp = None

    def _discard_all_temps(self) -> None:
        for entry in self._entries:
            self._close_temp(entry)

    # -- posición por tarjeta ------------------------------------------------------------------

    def _on_radio(self, placement: InsertPlacement, checked: bool) -> None:
        if not checked or self._syncing:
            return
        self.page_spin.setEnabled(placement not in _NO_REFERENCE)
        self._set_position(placement, None if placement in _NO_REFERENCE else int(self.page_spin.value()))

    def _on_spin_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._set_position(self.placement(), None if self.placement() in _NO_REFERENCE else int(value))

    def _set_position(self, placement: InsertPlacement, reference: int | None) -> None:
        """Aplica la posición del selector a la tarjeta elegida (si hay una)."""
        entry = self._selected_entry()
        if entry is not None:
            entry.placement, entry.reference_page = placement, reference
        self._refresh(select_id=entry.entry_id if entry is not None else None)

    def _apply_to_all(self) -> None:
        placement, reference = self.placement(), self.reference_page()
        for entry in self._entries:
            entry.placement, entry.reference_page = placement, reference
        self._refresh(select_id=self._selected_id())

    def _show_position(self, entry: _Entry) -> None:
        """Pone en el selector la posición de ``entry`` sin disparar cambios."""
        self._syncing = True
        try:
            self._placements[entry.placement].setChecked(True)
            if entry.reference_page is not None:
                self.page_spin.setValue(min(max(entry.reference_page, 1), self._total))
            self.page_spin.setEnabled(entry.placement not in _NO_REFERENCE)
        finally:
            self._syncing = False

    def _on_selection_changed(self) -> None:
        if self._syncing:
            return
        entry = self._selected_entry()
        if entry is not None:
            self._show_position(entry)
        self._update_buttons()

    # -- estado -------------------------------------------------------------------------------

    def _source_of(self, entry: _Entry) -> InsertSource:
        if entry.kind is _Kind.IMAGE:
            return InsertImageSource(
                entry.path, placement=entry.placement, reference_page=entry.reference_page
            )
        return InsertPdfSource(
            entry.path,
            pages=entry.pages,
            placement=entry.placement,
            reference_page=entry.reference_page,
        )

    def _page_count_of(self, entry: _Entry) -> int:
        return entry.page_count if entry.pages is None else len(entry.pages)

    def _new_pages(self) -> int:
        return sum(self._page_count_of(entry) for entry in self._entries)

    def _images(self) -> int:
        return sum(entry.kind is _Kind.IMAGE for entry in self._entries)

    def _problem(self) -> FolioError | None:
        """Primer límite que se supera con la lista y las posiciones actuales."""
        images = self._images()
        if images > self._max_images:
            return InvalidImageCountError(images, MIN_IMAGES, self._max_images)
        if not self._entries:
            return None
        try:
            build_multi_insert_plan(
                [(entry.placement, entry.reference_page) for entry in self._entries],
                [self._page_count_of(entry) for entry in self._entries],
                self._total,
                max_pages=self._max_pages,
            )
        except FolioError as error:
            return error
        return None

    def _position_text(self, entry: _Entry) -> str:
        text = strings_es.InsertPagesDialog
        if entry.placement is InsertPlacement.BEGINNING:
            return text.POS_BEGINNING
        if entry.placement is InsertPlacement.END:
            return text.POS_END
        template = (
            text.POS_BEFORE if entry.placement is InsertPlacement.BEFORE_PAGE else text.POS_AFTER
        )
        return template.format(page=entry.reference_page)

    def _pages_text(self, entry: _Entry) -> str:
        text = strings_es.InsertPagesDialog
        if entry.kind is _Kind.IMAGE:
            return text.PAGES_IMAGE
        count = self._page_count_of(entry)
        if entry.pages is None:
            return text.PAGES_ALL_ONE if count == 1 else text.PAGES_ALL.format(count=count)
        shown = format_page_selection(entry.pages, entry.page_count)
        if count == 1:
            return text.PAGES_SUBSET_ONE.format(range=shown)
        return text.PAGES_SUBSET.format(range=shown, count=count)

    def _refresh(
        self,
        *,
        select: int | None = None,
        select_id: int | None = None,
        select_last: bool = False,
    ) -> None:
        """Reconstruye las tarjetas (con las miniaturas ya cargadas) y el estado."""
        text = strings_es.InsertPagesDialog
        if select_last and self._entries:
            select_id = self._entries[-1].entry_id
        elif select is not None and 0 <= select < len(self._entries):
            select_id = self._entries[select].entry_id
        was_blocked = self.list_widget.blockSignals(True)
        try:
            self.list_widget.clear()
            for entry in self._entries:
                item = QListWidgetItem(self._icons.get(entry.entry_id, self._placeholder), entry.name)
                item.setData(PATH_ROLE, str(entry.path))
                item.setData(_ID_ROLE, entry.entry_id)
                item.setData(_PAGES_ROLE, self._pages_text(entry))
                item.setData(_POSITION_ROLE, self._position_text(entry))
                kind = text.KIND_IMAGE if entry.kind is _Kind.IMAGE else text.KIND_PDF
                item.setToolTip(
                    text.CARD_TIP.format(
                        name=entry.name,
                        kind=kind,
                        pages=self._pages_text(entry),
                        position=self._position_text(entry),
                    )
                )
                self.list_widget.addItem(item)
                if entry.entry_id == select_id:
                    self.list_widget.setCurrentItem(item)
                    item.setSelected(True)
        finally:
            self.list_widget.blockSignals(was_blocked)
        for entry in self._entries:
            self._request_thumbnail(entry)
        selected = self._selected_entry()
        if selected is not None:
            self._show_position(selected)
        self._update_status()

    def _update_status(self) -> None:
        text = strings_es.InsertPagesDialog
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
        self.apply_all_button.setEnabled(count >= 2)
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
