"""Integration tests for shared Felt Emerald theme, vector icons, and chrome widgets."""

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from theme import THEME, apply_theme
from ui_icons import app_window_icon, format_icon_pixmap, trophy_pixmap
from ui_widgets import (
    FooterToolbar,
    PillBadge,
    StatChip,
    SurfacePanel,
    TournamentHeader,
    WinnerDialog,
    keycap_badge,
    paint_dot_grid,
)

_ICON_SIZE = 48
_WINDOW_ICON_SIZES = 5


@pytest.fixture(scope="module")
def app() -> Iterator[QApplication]:
    with pytest.MonkeyPatch.context() as env:
        env.setenv("QT_QPA_PLATFORM", "offscreen")
        instance = QApplication.instance() or QApplication([])
        assert isinstance(instance, QApplication)
        instance.setQuitOnLastWindowClosed(False)
        yield instance


def test_vector_icons_render_non_empty_pixmaps(app: QApplication) -> None:
    for framed in (True, False):
        trophy = trophy_pixmap(_ICON_SIZE, framed=framed)
        assert not trophy.isNull()
        assert trophy.deviceIndependentSize().toSize().width() == _ICON_SIZE
    for kind in ("single", "double", "chip"):
        for framed in (True, False):
            pixmap = format_icon_pixmap(kind, 40, framed=framed)
            assert not pixmap.isNull()
    icon = app_window_icon()
    assert not icon.isNull()
    assert len(icon.availableSizes()) == _WINDOW_ICON_SIZES


def test_shared_chrome_widgets(app: QApplication) -> None:
    pill = PillBadge("Round 2", "accent")
    chip = StatChip("Players", "15 / 16")
    panel = SurfacePanel("Leaderboard", right_text="Chips")
    badge = keycap_badge("Ctrl+Z")
    header = TournamentHeader("Chip Tournament")
    footer = FooterToolbar(show_legend=True)
    try:
        assert pill.objectName() == "pillAccent"
        pill.set_variant("hold")
        assert pill.objectName() == "pillHold"
        assert chip.value_label.text() == "15 / 16"
        chip.set_value("14 / 16")
        assert chip.value_label.text() == "14 / 16"
        assert panel.header_frame is not None
        assert badge.text() == "Ctrl+Z"
        header.set_primary_pill("Round 2", "accent")
        header.set_hold_pill("1 on hold")
        header.set_file_display("Tournament file: /tmp/example_event.json")
        assert header.file_chip.text() == "example_event.json"
        assert header.file_chip.toolTip() == "/tmp/example_event.json"
        header.set_file_display("Viewing only: legacy JSON")
        assert header.file_chip.text() == "Viewing only: legacy JSON"
        header.set_file_display("")
        assert header.file_chip.isHidden()
        assert footer.left_layout is not None and footer.right_layout is not None
    finally:
        for widget in (pill, chip, panel, badge, header, footer):
            widget.deleteLater()


def test_winner_dialog_selects_player(app: QApplication) -> None:
    parent = QWidget()
    apply_theme(parent)
    dialog = WinnerDialog(
        match_label="R2M1",
        table_number=1,
        choices=(("Jordan M.", 0), ("Reese N.", 1)),
        parent=parent,
    )
    try:
        assert "R2M1" in dialog.windowTitle() and "Table 1" in dialog.windowTitle()
        assert [button.text() for button in dialog.winner_buttons] == ["Jordan M.", "Reese N."]
        dialog.winner_buttons[1].click()
        assert dialog.selected_player == 1
    finally:
        dialog.deleteLater()
        parent.deleteLater()


def test_paint_dot_grid_draws_without_error(app: QApplication) -> None:
    image = QImage(64, 64, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    paint_dot_grid(painter, QRect(0, 0, 64, 64), spacing=16)
    painter.end()
    assert image.pixelColor(0, 0).name() == THEME.canvas_dot
