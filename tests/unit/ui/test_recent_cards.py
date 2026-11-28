"""Tarjetas de «Archivos recientes»: miniatura con respaldo de ícono, elisión y carpeta."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QFontMetrics, QImage
from pytestqt.qtbot import QtBot

from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.support.pdf_factory import make_text_pdf
from ui.welcome.recent_card import RecentCard, elide_two_lines, folder_label
from ui.welcome.recent_thumbnails import RecentThumbnailLoader
from ui.welcome.welcome_view import WelcomeView


def test_folder_label_is_the_parent_folder_name_or_the_drive() -> None:
    assert folder_label(Path(r"C:\Users\ana\Documentos\a.pdf")) == "Documentos"
    assert folder_label(Path("C:\\a.pdf")) == "C:\\"


def test_elide_two_lines_keeps_short_names_and_limits_long_ones() -> None:
    metrics = QFontMetrics(QFont())
    assert elide_two_lines("corto.pdf", metrics, 134) == "corto.pdf"
    long_name = "Contrato de servicios con el proveedor externo - versión final revisada 2024.pdf"
    shown = elide_two_lines(long_name, metrics, 134)
    lines = shown.split("\n")
    assert len(lines) == 2
    assert all(metrics.horizontalAdvance(line) <= 134 for line in lines)
    assert lines[1].endswith(".pdf")  # la extensión se conserva
    assert long_name.startswith(lines[0] + " ")  # corta en un espacio, no en mitad de palabra


def test_card_label_elides_with_the_widget_width(qtbot: QtBot) -> None:
    card = RecentCard(Path("C:\\Docs\\" + "x" * 90 + ".pdf"))
    qtbot.addWidget(card)
    card.show()
    qtbot.wait(20)
    assert "\n" in card.name_label.text()
    assert card.name_label.full_text.startswith("xxx")
    assert card.toolTip().endswith(".pdf")


def test_card_starts_with_pdf_icon_and_ignores_empty_thumbnail(qtbot: QtBot) -> None:
    card = RecentCard(Path("C:\\Docs\\a.pdf"))
    qtbot.addWidget(card)
    assert not card.has_thumbnail
    assert not card.thumb_label.pixmap().isNull()
    card.set_thumbnail(None)
    card.set_thumbnail(QImage())
    assert not card.has_thumbnail


def test_welcome_view_without_loader_shows_icons_only(qtbot: QtBot, tmp_path: Path) -> None:
    view = WelcomeView()
    qtbot.addWidget(view)
    view.set_recent_files([tmp_path / f"{n}.pdf" for n in range(8)])
    assert len(view.recent_cards) == 5
    assert not any(card.has_thumbnail for card in view.recent_cards)
    view.set_recent_files([])
    assert view.recent_cards == []


def test_thumbnails_load_in_background_and_failures_fall_back_to_icon(
    qtbot: QtBot, tmp_path: Path
) -> None:
    good = make_text_pdf(tmp_path / "bueno.pdf", 2)
    broken = tmp_path / "roto.pdf"
    broken.write_bytes(b"%PDF-1.4 basura")
    missing = tmp_path / "no_existe.pdf"
    loader = RecentThumbnailLoader(PyMuPdfAdapter())
    view = WelcomeView(thumbnails=loader)
    qtbot.addWidget(view)
    view.set_recent_files([good, broken, missing])
    assert not any(card.has_thumbnail for card in view.recent_cards)  # al inicio: ícono
    assert loader.wait()
    assert [card.has_thumbnail for card in view.recent_cards] == [True, False, False]
    assert not view.recent_cards[1].thumb_label.pixmap().isNull()  # sigue el ícono PDF
    loader.shutdown()


def test_cancelled_requests_are_not_delivered(qtbot: QtBot, tmp_path: Path) -> None:
    pdf = make_text_pdf(tmp_path / "a.pdf", 1)
    loader = RecentThumbnailLoader(PyMuPdfAdapter())
    received: list[QImage | None] = []
    loader.request(pdf, received.append)
    loader.cancel_pending()
    loader.wait()
    assert received == []
    loader.request(pdf, received.append)
    loader.wait()
    assert len(received) == 1 and received[0] is not None
    loader.request(pdf, received.append)  # segunda vez: sale de la caché
    loader.wait()
    assert len(received) == 2
    loader.shutdown()
