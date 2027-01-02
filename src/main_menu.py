"""Launch the Tourney desktop main menu."""

import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QKeyEvent,
    QKeySequence,
    QResizeEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpacerItem,
    QStackedLayout,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bracket import shuffle_names
from bracket_preview import _display_match_id, build_preview
from bracket_view import BracketView
from chip_tournament import ChipTournament
from chip_tournament import champion_index as chip_champion
from chip_tournament import eligible_players as chip_eligible
from chip_tournament import hold_player as hold_chip_player
from chip_tournament import record_result as record_chip_result
from chip_tournament import resume_player as resume_chip_player
from chip_tournament import start_tournament as start_chip_tournament
from chip_tournament import withdraw_player as withdraw_chip_player
from chip_view import ChipView
from player_entry import PlayerEntry
from table_scheduler import SchedulingResult, schedule_tables
from theme import THEME, apply_theme, propagate_font
from tournament_file import (
    HoldRecord,
    ResultRecord,
    TournamentDocument,
    TournamentSnapshot,
    WithdrawalRecord,
    read_tournament_file,
    save_document,
    undo_result,
)
from tournament_state import (
    TournamentState,
    champion_index,
    eligible_players,
    match_players,
    record_result,
)
from tournament_state import hold_player as hold_bracket_player
from tournament_state import resume_player as resume_bracket_player
from tournament_state import (
    withdraw_player as withdraw_bracket_player,
)
from ui_icons import app_window_icon, trophy_pixmap
from ui_metrics import (
    BODY_POINT_SIZE,
    BUTTON_HEIGHT,
    LAYOUT_SPACING,
    MINIMUM_SCALE,
    OPERATOR_DIALOG_SCALE,
    PAGE_MARGIN,
    REFERENCE_HEIGHT,
    REFERENCE_WIDTH,
)
from ui_widgets import (
    DotGridWidget,
    FormatCardButton,
    ShortcutButton,
    SurfacePanel,
    section_divider,
)

_SCALE_CHANGE_THRESHOLD = 0.01
_PLAYER_ROLE = Qt.ItemDataRole.UserRole
_HOLD_ROLE = Qt.ItemDataRole.UserRole + 1
_PLAYING_ROLE = Qt.ItemDataRole.UserRole + 2


def _participant_names(state: TournamentSnapshot) -> tuple[str, ...]:
    return (
        state.draw.names
        if isinstance(state, TournamentState)
        else tuple(p.name for p in state.players)
    )


def _participant_on_hold(state: TournamentSnapshot, index: int) -> bool:
    return (
        index in state.on_hold
        if isinstance(state, TournamentState)
        else state.players[index].on_hold
    )


def _participant_assignments(state: TournamentSnapshot, index: int) -> dict[str, int | None]:
    if isinstance(state, TournamentState):
        return {
            item.match_id: item.table_number
            for item in state.progress
            if item.status == "in_progress" and index in match_players(state, item.match_id)
        }
    return {
        match.identifier: match.table_number
        for match in state.rounds[-1].matches
        if match.table_number is not None and index in match.players
    }


def _participant_status(state: TournamentSnapshot, index: int) -> str:
    if isinstance(state, TournamentState):
        if index in state.withdrawn:
            return "Withdrawn"
        eligible, champion = eligible_players(state), champion_index(state)
    else:
        player = state.players[index]
        if player.withdrawn_round is not None:
            return f"Withdrawn · {player.forfeited_chips} chips forfeited"
        eligible, champion = chip_eligible(state), chip_champion(state)
    if champion == index:
        return "Winner"
    if index not in eligible:
        return "Eliminated"
    if _participant_on_hold(state, index):
        return "On hold"
    if assignments := _participant_assignments(state, index):
        identifier, table = next(iter(assignments.items()))
        status = f"Playing · {_display_match_id(identifier)} · Table {table}"
    else:
        status = "Waiting for next match"
    return status


def _hold_tooltip(*, selected: bool, eligible: bool, on_hold: bool, playing: bool) -> str:
    if not selected:
        return "Select an active player to put them on hold or resume them."
    if not eligible:
        return "Only active players can be put on hold."
    if on_hold:
        return "Return this player to table scheduling immediately."
    if playing:
        return (
            "Pause their current match, free their table, and hold future assignments "
            "until you resume them."
        )
    return "Pause table assignments for this player until you resume them."


def _withdraw_tooltip(*, selected: bool, eligible: bool) -> str:
    if not selected:
        return "Select an active player to withdraw them from the tournament."
    if not eligible:
        return "Only active players can be withdrawn."
    return "Remove the selected player from the tournament (prompts to confirm)."


def _apply_hold_change(
    state: TournamentSnapshot, player_index: int, *, on_hold: bool
) -> TournamentSnapshot:
    if isinstance(state, TournamentState):
        return (
            hold_bracket_player(state, player_index)
            if on_hold
            else resume_bracket_player(state, player_index)
        )
    return (
        hold_chip_player(state, player_index)
        if on_hold
        else resume_chip_player(state, player_index)
    )


def _hold_undo_description(name: str, *, on_hold: bool, tables_changed: bool) -> str:
    if on_hold:
        if tables_changed:
            return (
                f"Undo putting {name} on hold? This restores the previous table assignments. "
                "Stop any affected play before confirming."
            )
        return f"Undo putting {name} on hold? {name} will return to normal table scheduling."
    if tables_changed:
        return (
            f"Undo resuming {name}? This returns {name} to hold and restores the previous "
            "table assignments. Stop any affected play before confirming."
        )
    return f"Undo resuming {name}? {name} will return to hold."


def _status_color(status: str) -> str:
    if status.startswith(("Playing", "Winner")):
        return THEME.winner_green
    if status == "On hold":
        return THEME.hold_accent
    if status.startswith("Withdrawn"):
        return THEME.forfeit_red
    if status == "Eliminated":
        return THEME.text_dim
    return THEME.text_muted


class _PlayersDialog(QDialog):
    """Inspect the full roster and put players on hold, resume them, or withdraw them."""

    def __init__(self, state: TournamentSnapshot, parent: QWidget) -> None:
        super().__init__(parent)
        self.player_index: int | None = None
        self.action: str | None = None
        self.setWindowTitle("Players")
        self.setMinimumSize(680, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)
        panel = SurfacePanel("Tournament Roster")
        self.roster = QTreeWidget()
        self.roster.setObjectName("surfaceTree")
        self.roster.setHeaderLabels(["Player", "Status"])
        self.roster.setRootIsDecorated(False)
        self.roster.setAlternatingRowColors(True)
        self.roster.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.roster.setAccessibleName("Tournament participants")
        self.roster.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.roster.header().setStretchLastSection(True)
        self._populate(state)
        panel.body_layout.addWidget(self.roster, 1)
        layout.addWidget(panel, 1)
        layout.addLayout(self._build_buttons())
        self.roster.itemSelectionChanged.connect(self._selection_changed)
        self._selection_changed()
        font = QFont(self.font())
        font.setPointSizeF(BODY_POINT_SIZE * OPERATOR_DIALOG_SCALE * 0.75)
        propagate_font(self, font)

    def _build_buttons(self) -> QHBoxLayout:
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        close = QPushButton("Close")
        close.setObjectName("ghostButton")
        self.hold_button = QPushButton("Put on Hold")
        self.withdraw_button = QPushButton("Withdraw…")
        self.withdraw_button.setObjectName("dangerGhostButton")
        close.clicked.connect(self.reject)
        self.hold_button.clicked.connect(self._toggle_hold)
        self.withdraw_button.clicked.connect(self._choose_withdraw)
        buttons.addWidget(close)
        buttons.addStretch()
        for button in (self.hold_button, self.withdraw_button):
            buttons.addWidget(button)
        for button in (close, self.hold_button, self.withdraw_button):
            button.setMinimumHeight(round(BUTTON_HEIGHT * OPERATOR_DIALOG_SCALE * 0.75))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoDefault(False)
        return buttons

    def _populate(self, state: TournamentSnapshot) -> None:
        names = _participant_names(state)
        eligible = (
            eligible_players(state) if isinstance(state, TournamentState) else chip_eligible(state)
        )
        for index, name in enumerate(names):
            label = f"{name} · Player {index + 1}" if names.count(name) > 1 else name
            status = _participant_status(state, index)
            item = QTreeWidgetItem([label, status])
            item.setForeground(1, QColor(_status_color(status)))
            if index not in eligible:
                item.setForeground(0, QColor(THEME.text_dim))
            item.setData(0, _PLAYER_ROLE, index)
            item.setData(1, _PLAYER_ROLE, index in eligible)
            item.setData(0, _HOLD_ROLE, _participant_on_hold(state, index))
            item.setData(0, _PLAYING_ROLE, bool(_participant_assignments(state, index)))
            self.roster.addTopLevelItem(item)

    def _selection_changed(self) -> None:
        item = self.roster.currentItem()
        selected = item is not None
        eligible = bool(item and item.data(1, _PLAYER_ROLE))
        on_hold = bool(item and item.data(0, _HOLD_ROLE))
        playing = bool(item and item.data(0, _PLAYING_ROLE))
        self.hold_button.setEnabled(eligible)
        self.hold_button.setText("Resume" if on_hold else "Put on Hold")
        self.hold_button.setToolTip(
            _hold_tooltip(selected=selected, eligible=eligible, on_hold=on_hold, playing=playing)
        )
        self.withdraw_button.setEnabled(eligible)
        self.withdraw_button.setToolTip(_withdraw_tooltip(selected=selected, eligible=eligible))

    def _toggle_hold(self) -> None:
        item = self.roster.currentItem()
        if item is not None and self.hold_button.isEnabled():
            self.player_index = int(item.data(0, _PLAYER_ROLE))
            self.action = "resume" if bool(item.data(0, _HOLD_ROLE)) else "hold"
            self.accept()

    def _choose_withdraw(self) -> None:
        item = self.roster.currentItem()
        if item is not None and self.withdraw_button.isEnabled():
            self.player_index = int(item.data(0, _PLAYER_ROLE))
            self.action = "withdraw"
            self.accept()


class _MessageDialog(QMessageBox):
    """Enlarge standard message boxes while preserving their natural proportions."""

    def __init__(self, title: str, text: str, parent: QWidget, *, warning: bool = False) -> None:
        super().__init__(
            QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Question,
            title,
            text,
            QMessageBox.StandardButton.Ok
            if warning
            else QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            parent,
        )
        self.setDefaultButton(
            QMessageBox.StandardButton.Ok if warning else QMessageBox.StandardButton.No
        )
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._enlarged = False

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._enlarged:
            return
        self._enlarged = True
        original = self.size()
        button_sizes = [button.sizeHint() for button in self.buttons()]
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * OPERATOR_DIALOG_SCALE)
        propagate_font(self, font)
        for button, size in zip(self.buttons(), button_sizes, strict=True):
            button.setMinimumSize(
                round(size.width() * OPERATOR_DIALOG_SCALE),
                round(size.height() * OPERATOR_DIALOG_SCALE),
            )
        self._enlarge_layout(
            round(original.width() * OPERATOR_DIALOG_SCALE),
            round(original.height() * OPERATOR_DIALOG_SCALE),
        )

    def _enlarge_layout(self, width: int, height: int) -> None:
        layout = self.layout()
        assert isinstance(layout, QGridLayout)
        margins = layout.contentsMargins()
        layout.setContentsMargins(
            round(margins.left() * OPERATOR_DIALOG_SCALE),
            round(margins.top() * OPERATOR_DIALOG_SCALE),
            round(margins.right() * OPERATOR_DIALOG_SCALE),
            round(margins.bottom() * OPERATOR_DIALOG_SCALE),
        )
        layout.setSpacing(round(layout.spacing() * OPERATOR_DIALOG_SCALE))
        margins = layout.contentsMargins()
        spacer = QSpacerItem(
            max(0, width - margins.left() - margins.right()),
            max(0, height - layout.minimumSize().height() - layout.verticalSpacing()),
            QSizePolicy.Policy.Minimum,
            QSizePolicy.Policy.Minimum,
        )
        # Keep Qt's message-box sizing while reserving the requested enlargement.
        layout.addItem(spacer, layout.rowCount(), 0, 1, layout.columnCount())
        layout.activate()
        self.setMinimumSize(width, height)


class _SchedulingThread(QThread):
    scheduled = Signal(object, int)
    failed = Signal(str, int)

    def __init__(self, state: TournamentState, generation: int, parent: QWidget) -> None:
        super().__init__(parent)
        self._state = state
        self._generation = generation

    def run(self) -> None:
        try:
            result = schedule_tables(self._state)
        except Exception as error:
            self.failed.emit(str(error), self._generation)
        else:
            self.scheduled.emit(result, self._generation)


class MainMenu(QDialog):
    """Choose a tournament format or exit the application."""

    format_selected = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.tournament: TournamentState | None = None
        self._init_scheduling()
        self._ui_scale = -1.0
        self.setWindowTitle("Tourney")
        self.setWindowIcon(app_window_icon())
        apply_theme(self)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(640, 600)
        self.resize(1280, 800)

        self.logo_label = QLabel()
        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label = QLabel("Tourney")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_label = QLabel("Choose a tournament format.")
        self.subtitle_label.setObjectName("subtitleLabel")
        self.subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._build_menu_buttons()
        self._build_layout(self.title_label, self.subtitle_label)
        self._apply_scale()

        self.single_button.setFocus()

    def _build_menu_buttons(self) -> None:
        self.single_button = FormatCardButton(
            "&Single Elimination",
            "single",
            meta="2–64 players",
            description="One loss eliminates a player. Fast knockout bracket to the final.",
        )
        self.double_button = FormatCardButton(
            "&Double Elimination",
            "double",
            meta="2–64 players",
            description=(
                "Two losses to eliminate. Full winners' & losers' brackets with grand final reset."
            ),
        )
        self.chip_button = FormatCardButton(
            "&Chip Tournament",
            "chip",
            meta="1–10 starting chips",
            description=(
                "Random fair pairings each round. Lose a match, lose a chip — last chips win."
            ),
        )
        self.load_button = ShortcutButton("&Load Tournament", "Ctrl+O")
        self.exit_button = QPushButton("E&xit")
        self.exit_button.setObjectName("ghostButton")
        self.exit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.single_button.clicked.connect(self._select_single)
        self.double_button.clicked.connect(self._select_double)
        self.chip_button.clicked.connect(self._select_chip)
        self.load_button.clicked.connect(self._load_tournament)
        self.exit_button.clicked.connect(self.close)

    def _menu_buttons(self) -> tuple[QPushButton, ...]:
        return (
            self.single_button,
            self.double_button,
            self.chip_button,
            self.load_button,
            self.exit_button,
        )

    def _init_scheduling(self) -> None:
        self._pending_reset_zoom = False
        self.chip_tournament: ChipTournament | None = None
        self.scheduling_result: SchedulingResult | None = None
        self._schedule_generation = 0
        self._scheduling_threads: set[_SchedulingThread] = set()
        self._closing = False
        self.document: TournamentDocument | None = None
        self.tournament_path: Path | None = None
        self._pending_document: TournamentDocument | None = None
        self._pending_path: Path | None = None
        self._pending_status = ""
        self._saving = False

    def _format_buttons(self) -> tuple[FormatCardButton, ...]:
        return (self.single_button, self.double_button, self.chip_button)

    def _build_layout(self, title: QLabel, subtitle: QLabel) -> None:
        self.menu_page = DotGridWidget()
        self._menu_layout = QVBoxLayout(self.menu_page)
        self._menu_content = QWidget()
        self._menu_content.setFixedWidth(540)
        self._menu_content_layout = QVBoxLayout(self._menu_content)
        layout = self._menu_content_layout
        layout.setContentsMargins(0, 0, 0, 0)
        self._menu_layout.addStretch()
        self._menu_layout.addWidget(self._menu_content, 0, Qt.AlignmentFlag.AlignHCenter)
        self._menu_layout.addStretch()
        layout.addWidget(self.logo_label, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(12)
        for button in self._format_buttons():
            button.setAutoDefault(True)
            layout.addWidget(button)
        layout.addSpacing(8)
        layout.addWidget(section_divider())
        layout.addSpacing(4)
        layout.addLayout(self._build_menu_footer())
        self.setTabOrder(self.single_button, self.double_button)
        self.setTabOrder(self.double_button, self.chip_button)
        self.setTabOrder(self.chip_button, self.load_button)
        self.setTabOrder(self.load_button, self.exit_button)
        self._build_pages()

    def _build_menu_footer(self) -> QHBoxLayout:
        self._menu_footer_row = QHBoxLayout()
        self._menu_footer_row.setContentsMargins(0, 0, 0, 0)
        self._menu_footer_row.setSpacing(12)
        self.load_button.setAutoDefault(True)
        self.exit_button.setAutoDefault(True)
        self._menu_footer_row.addWidget(self.load_button, 1)
        self._menu_footer_row.addWidget(self.exit_button)
        return self._menu_footer_row

    def _build_pages(self) -> None:
        self.player_entry = PlayerEntry()
        self.player_entry.back_requested.connect(self._show_menu)
        self.player_entry.start_requested.connect(self._show_preview)
        self.bracket_view = BracketView()
        self.bracket_view.back_requested.connect(self._show_setup)
        self.bracket_view.save_requested.connect(self._save_tournament)
        self.bracket_view.result_requested.connect(self._record_result)
        self.bracket_view.undo_requested.connect(self._undo_result)
        self.bracket_view.players_requested.connect(self._show_players)
        self.bracket_view.resume_requested.connect(self._resume_players)
        self.chip_view = ChipView()
        self.chip_view.back_requested.connect(self._show_menu)
        self.chip_view.save_requested.connect(self._save_tournament)
        self.chip_view.result_requested.connect(self._record_chip_result)
        self.chip_view.undo_requested.connect(self._undo_result)
        self.chip_view.players_requested.connect(self._show_players)
        self.chip_view.resume_requested.connect(self._resume_players)
        self.pages = QStackedLayout(self)
        self.pages.setContentsMargins(0, 0, 0, 0)
        self.pages.addWidget(self.menu_page)
        self.pages.addWidget(self.player_entry)
        self.pages.addWidget(self.bracket_view)
        self.pages.addWidget(self.chip_view)
        self.setMinimumSize(self.minimumSize().expandedTo(self.pages.minimumSize()))
        shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Open), self.menu_page)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.load_button.click)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Scale controls against the full-HD reference as the window changes."""
        super().resizeEvent(event)
        if hasattr(self, "pages"):
            self._apply_scale()

    def _apply_scale(self) -> None:
        scale = max(
            MINIMUM_SCALE,
            min(1.0, self.width() / REFERENCE_WIDTH, self.height() / REFERENCE_HEIGHT),
        )
        if abs(scale - self._ui_scale) < _SCALE_CHANGE_THRESHOLD:
            return
        self._ui_scale = scale
        font = QFont(self.font())
        font.setPointSizeF(BODY_POINT_SIZE * scale)
        application = QApplication.instance()
        if isinstance(application, QApplication):
            application.setFont(font)
        propagate_font(self, font)
        heading = QFont(font)
        heading.setPointSizeF(38 * scale)
        heading.setBold(True)
        self.title_label.setFont(heading)
        self.logo_label.setPixmap(trophy_pixmap(round(60 * scale), framed=True))
        margin = round(PAGE_MARGIN * scale)
        menu_width = min(round(820 * scale), max(480, self.width() - 2 * margin))
        self._menu_content.setFixedWidth(menu_width)
        self._menu_content_layout.setSpacing(round(LAYOUT_SPACING * scale * 0.85))
        self._menu_footer_row.setSpacing(round(12 * scale))
        self._menu_layout.setContentsMargins(margin, margin, margin, margin)
        card_font = QFont(font)
        card_font.setBold(True)
        for card_button in self._format_buttons():
            card_button.setFont(card_font)
            card_button.apply_scale(scale)
        self.load_button.setMinimumHeight(round(BUTTON_HEIGHT * scale))
        self.exit_button.setMinimumHeight(round(BUTTON_HEIGHT * scale))
        self.exit_button.setMinimumWidth(round(132 * scale))
        self.player_entry._apply_scale(scale)
        self.bracket_view._apply_scale(scale)
        self.chip_view._apply_scale(scale)

    @Slot()
    def _select_single(self) -> None:
        self._select_format("Single Elimination")

    @Slot()
    def _select_double(self) -> None:
        self._select_format("Double Elimination")

    @Slot()
    def _select_chip(self) -> None:
        self._select_format("Chip Tournament")

    def _select_format(self, tournament_format: str) -> None:
        self.player_entry.set_format(tournament_format)
        for button in self._menu_buttons():
            button.setDefault(False)
        self.pages.setCurrentWidget(self.player_entry)
        self.player_entry.name_input.setFocus()
        self.format_selected.emit(tournament_format)

    @Slot()
    def _show_menu(self) -> None:
        if self._pending_document is not None or self._saving:
            return
        if self.pages.currentWidget() is not self.menu_page:
            answer = self._confirm_action("Return to Main Menu?", "Return to the main menu?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.pages.setCurrentWidget(self.menu_page)
        self.single_button.setFocus()

    @Slot(str, list, int)
    def _show_preview(self, tournament_format: str, names: list[str], table_count: int) -> None:
        if self._pending_document is not None or self._saving:
            return
        default_path = self._default_tournament_path(tournament_format, len(names))
        path = self._choose_tournament_path("Create Tournament File", default_path)
        if path is None:
            return
        if tournament_format == "Chip Tournament":
            counts = [
                count for count in self.player_entry.player_chip_counts() if count is not None
            ]
            try:
                candidate = TournamentDocument(start_chip_tournament(names, counts, table_count))
                self._commit_document(candidate, path)
            except ValueError as error:
                self._show_warning("Could Not Start Tournament", str(error))
            return
        draw = build_preview(shuffle_names(names), tournament_format)
        self._pending_document = TournamentDocument(
            TournamentState(draw, tuple(names), table_count, draw_locked=True)
        )
        self._pending_path = path
        self._pending_reset_zoom = True
        self._schedule_tables()

    def _present_tournament(self, state: TournamentState) -> None:
        self.chip_tournament = None
        self.tournament = state
        self.bracket_view.show_tournament(self.tournament)
        for button in self._menu_buttons():
            button.setDefault(False)
        self.pages.setCurrentWidget(self.bracket_view)
        self.bracket_view.graphics.horizontalScrollBar().setValue(0)
        self.bracket_view.graphics.verticalScrollBar().setValue(0)
        self.bracket_view.back_button.setFocus()

    def _present_chip_tournament(self, state: ChipTournament) -> None:
        self._schedule_generation += 1
        self.tournament = None
        self.scheduling_result = None
        self.bracket_view.set_scheduling(False)
        self.chip_tournament = state
        self.chip_view.show_tournament(self.chip_tournament)
        for button in self._menu_buttons():
            button.setDefault(False)
        self.pages.setCurrentWidget(self.chip_view)
        self.chip_view.back_button.setFocus()

    @Slot(str, int)
    def _record_chip_result(self, match_id: str, winner_index: int) -> None:
        if (
            self.chip_tournament is None
            or self.document is None
            or self._pending_document
            or self._saving
        ):
            return
        try:
            updated = record_chip_result(self.chip_tournament, match_id, winner_index)
        except ValueError as error:
            self._show_warning("Could Not Record Result", str(error))
            return
        self._save_result(match_id, winner_index, updated)

    def _save_result(self, match_id: str, winner_index: int, updated: TournamentSnapshot) -> None:
        assert self.document is not None and self.tournament_path is not None
        candidate = TournamentDocument(
            updated,
            (*self.document.history, ResultRecord(match_id, winner_index, self.document.state)),
        )
        if isinstance(updated, TournamentState):
            self._pending_document = candidate
            self._pending_path = self.tournament_path
            self._schedule_tables()
        else:
            self._commit_document(candidate, self.tournament_path)

    def _schedule_tables(self) -> None:
        assert self._pending_document is not None
        state = self._pending_document.state
        assert isinstance(state, TournamentState)
        self._schedule_generation += 1
        self._pending_status = self.bracket_view.status_label.text()
        self.bracket_view.set_scheduling(True)
        self._update_file_controls()
        if state.draw.tournament_format == "Single Elimination":
            try:
                result = schedule_tables(state)
            except Exception as error:
                self._schedule_failed(str(error), self._schedule_generation)
            else:
                self._apply_schedule(result, self._schedule_generation)
            return
        worker = _SchedulingThread(state, self._schedule_generation, self)
        self._scheduling_threads.add(worker)
        worker.scheduled.connect(self._apply_schedule)
        worker.failed.connect(self._schedule_failed)
        worker.finished.connect(self._retire_worker)
        worker.start()

    @Slot(object, int)
    def _apply_schedule(self, result: SchedulingResult, generation: int) -> None:
        if generation != self._schedule_generation or self._closing:
            return
        if self._pending_document is None or self._pending_path is None:
            return
        graphics = self.bracket_view.graphics
        reset_zoom = self._pending_reset_zoom
        position = (graphics.horizontalScrollBar().value(), graphics.verticalScrollBar().value())
        candidate = replace(self._pending_document, state=result.state)
        if self._commit_document(candidate, self._pending_path):
            self.scheduling_result = result
        self._finish_pending()
        if not reset_zoom:
            graphics.horizontalScrollBar().setValue(position[0])
            graphics.verticalScrollBar().setValue(position[1])

    @Slot(str, int)
    def _schedule_failed(self, message: str, generation: int) -> None:
        if generation != self._schedule_generation or self._closing or not self._pending_document:
            return
        self._finish_pending()
        self._show_warning("Could Not Schedule Matches", message)

    @Slot()
    def _retire_worker(self) -> None:
        worker = self.sender()
        assert isinstance(worker, _SchedulingThread)
        self._scheduling_threads.discard(worker)
        worker.deleteLater()
        if self._closing and not self._scheduling_threads:
            self.close()

    @Slot(str, int)
    def _record_result(self, match_id: str, winner_index: int) -> None:
        if (
            self.tournament is None
            or self.document is None
            or self.bracket_view.scheduling
            or self._saving
        ):
            return
        try:
            updated = record_result(self.tournament, match_id, winner_index)
        except ValueError as error:
            self._show_warning("Could Not Record Result", str(error))
            return
        self._save_result(match_id, winner_index, updated)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Let bounded native solves finish before their QThreads are destroyed."""
        self._closing = True
        self._schedule_generation += 1
        if self._scheduling_threads:
            self.setEnabled(False)
            event.ignore()
        else:
            self.done(QDialog.DialogCode.Rejected)
            event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Ignore Escape on the main window so an accidental keypress never exits the app."""
        if event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)

    def reject(self) -> None:
        """Ignore dialog rejection from Escape; closing uses close() / closeEvent()."""

    @Slot()
    def _show_setup(self) -> None:
        if self.tournament is not None and (self.tournament.draw_locked or self.document is None):
            self._show_menu()
            return
        self.pages.setCurrentWidget(self.player_entry)
        self.player_entry.name_input.setFocus()

    def _default_tournament_path(self, tournament_format: str, player_count: int) -> Path:
        directory = (
            self.tournament_path.parent
            if self.tournament_path is not None and self.tournament_path.parent.is_dir()
            else Path()
        )
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        format_name = tournament_format.lower().replace(" ", "_")
        stem = f"{timestamp}_{format_name}_{player_count}_players"
        candidate = directory / f"{stem}.json"
        suffix = 2
        while candidate.exists() or candidate == self.tournament_path:
            candidate = directory / f"{stem}_{suffix}.json"
            suffix += 1
        return candidate

    def _choose_tournament_path(self, title: str, default_path: Path) -> Path | None:
        selected, _ = QFileDialog.getSaveFileName(
            self,
            title,
            str(default_path),
            "Tournament JSON (*.json)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not selected:
            return None
        path = Path(selected)
        if path.suffix.lower() != ".json":
            path = path.with_name(path.name + ".json")
        if path.exists() and not self._confirm_overwrite(path):
            return None
        return path

    def _commit_document(self, candidate: TournamentDocument, path: Path) -> bool:
        self._saving = True
        self._update_file_controls()
        try:
            save_document(path, candidate)
        except (OSError, ValueError) as error:
            self._show_warning("Could Not Save Tournament", str(error))
            return False
        finally:
            self._saving = False
            self._update_file_controls()
        self.document = candidate
        self.tournament_path = path
        self.bracket_view.set_scheduling(False)
        if self._pending_reset_zoom:
            self.bracket_view.reset_zoom()
        self._present_snapshot(candidate.state)
        self._update_file_controls()
        return True

    def _present_snapshot(self, state: TournamentSnapshot) -> None:
        if isinstance(state, ChipTournament):
            self._present_chip_tournament(state)
        else:
            self._present_tournament(state)

    def _finish_pending(self) -> None:
        if self.bracket_view.scheduling:
            self.bracket_view.status_label.setText(self._pending_status)
        self._pending_document = None
        self._pending_path = None
        self._pending_reset_zoom = False
        self.bracket_view.set_scheduling(False)
        self._update_file_controls()
        if self.pages.currentWidget() is self.bracket_view:
            self.bracket_view.back_button.setFocus()

    def _update_file_controls(self) -> None:
        busy = self._pending_document is not None or self._saving
        editable = self.document is not None
        has_history = bool(self.document and self.document.history)
        undo_tooltip = (
            "Unavailable while viewing a read-only legacy tournament file."
            if not editable
            else "Reverse the most recent match result, hold change, or player withdrawal."
            if has_history
            else "No recorded actions to undo yet."
        )
        players_tooltip = (
            "View players, put someone on hold, or withdraw an active participant."
            if editable
            else "Unavailable while viewing a read-only legacy tournament file."
        )
        for view in (self.bracket_view, self.chip_view):
            view.read_only = not editable
            view.save_action.setEnabled(editable and not busy)
            view.undo_button.setEnabled(has_history and not busy)
            view.undo_button.setToolTip(undo_tooltip)
            view.back_button.setEnabled(not busy)
            view.players_button.setEnabled(editable and not busy)
            view.players_button.setToolTip(players_tooltip)
            text = (
                f"Tournament file: {self.tournament_path}"
                if editable
                else "Viewing only: legacy JSON"
            )
            view.file_label.setText(text)
            if not editable:
                view.back_button.setText("&Back to Menu")
        self.chip_view.busy = busy
        for view in (self.bracket_view, self.chip_view):
            view.sync_card_interactivity(editable=editable and not busy)
        self.player_entry.setEnabled(not busy)
        for button in self._menu_buttons():
            button.setEnabled(not busy)

    @Slot()
    def _undo_result(self) -> None:
        if (
            self.document is None
            or not self.document.history
            or self._pending_document
            or self._saving
        ):
            return
        answer = self._confirm_action("Undo Last Action?", self._undo_description())
        if answer != QMessageBox.StandardButton.Yes:
            return
        assert self.tournament_path is not None
        self._commit_document(undo_result(self.document), self.tournament_path)

    def _confirm_action(
        self, title: str, text: str, *, confirm_label: str | None = None
    ) -> QMessageBox.StandardButton:
        dialog = _MessageDialog(title, text, self)
        if confirm_label is not None:
            confirm = dialog.button(QMessageBox.StandardButton.Yes)
            cancel = dialog.button(QMessageBox.StandardButton.No)
            assert confirm is not None and cancel is not None
            confirm.setText(confirm_label.replace("&", "&&"))
            cancel.setText("Cancel")
        dialog.exec()
        button = dialog.clickedButton()
        answer = (
            dialog.standardButton(button) if button is not None else QMessageBox.StandardButton.No
        )
        dialog.deleteLater()
        return answer

    def _show_warning(self, title: str, text: str) -> None:
        dialog = _MessageDialog(title, text, self, warning=True)
        dialog.exec()
        dialog.deleteLater()

    def _undo_description(self) -> str:
        assert self.document is not None
        record = self.document.history[-1]
        if isinstance(record, WithdrawalRecord):
            name = _participant_names(record.before)[record.player_index]
            return (
                f"Undo {name}'s withdrawal? This restores the previous participants, chips, "
                "pairings, and table assignments. Stop any affected play before confirming."
            )
        if isinstance(record, HoldRecord):
            name = _participant_names(record.before)[record.player_index]
            tables_changed = self._active_assignments(record.before) != self._active_assignments(
                self.document.state
            )
            return _hold_undo_description(
                name, on_hold=record.on_hold, tables_changed=tables_changed
            )
        table = self._active_assignments(record.before)[record.match_id]
        current_box = next(
            (
                identifier
                for identifier, number in self._active_assignments(self.document.state).items()
                if number == table
            ),
            "unassigned",
        )
        return (
            f"Do you want to return table {table} assignment from {_display_match_id(current_box)} "
            f"back to {_display_match_id(record.match_id)}?"
        )

    def _show_players(self) -> None:
        if self.document is None or self._pending_document or self._saving:
            return
        dialog = _PlayersDialog(self.document.state, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.player_index is not None:
            if dialog.action == "withdraw":
                self._withdraw_player(dialog.player_index)
            elif dialog.action in {"hold", "resume"}:
                self._set_player_hold(dialog.player_index, on_hold=dialog.action == "hold")
        dialog.deleteLater()

    def _resume_players(self, player_indices: tuple[int, ...]) -> None:
        if self.document is None or self._pending_document or self._saving or not player_indices:
            return
        state = self.document.state
        names = _participant_names(state)
        label = " and ".join(names[index] for index in player_indices)
        answer = self._confirm_action(
            f"Resume {label}?",
            (
                f"Return {label} to table scheduling? If a table is available, "
                "their match will be assigned immediately."
            ),
            confirm_label="Resume",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        history = list(self.document.history)
        try:
            for index in player_indices:
                previous = state
                state = _apply_hold_change(state, index, on_hold=False)
                history.append(HoldRecord(index, False, previous))
        except ValueError as error:
            self._show_warning("Could Not Resume Player", str(error))
            return
        candidate = TournamentDocument(state, tuple(history))
        assert self.tournament_path is not None
        if isinstance(state, TournamentState):
            self._pending_document = candidate
            self._pending_path = self.tournament_path
            self._schedule_tables()
        else:
            self._commit_document(candidate, self.tournament_path)

    def _set_player_hold(self, player_index: int, *, on_hold: bool) -> None:
        if self.document is None or self._pending_document or self._saving:
            return
        state = self.document.state
        try:
            updated = _apply_hold_change(state, player_index, on_hold=on_hold)
        except ValueError as error:
            title = "Could Not Put Player on Hold" if on_hold else "Could Not Resume Player"
            self._show_warning(title, str(error))
            return
        candidate = TournamentDocument(
            updated, (*self.document.history, HoldRecord(player_index, on_hold, state))
        )
        assert self.tournament_path is not None
        if isinstance(updated, TournamentState):
            self._pending_document = candidate
            self._pending_path = self.tournament_path
            self._schedule_tables()
        else:
            self._commit_document(candidate, self.tournament_path)

    def _withdraw_player(self, player_index: int) -> None:
        if self.document is None or self._pending_document or self._saving:
            return
        state = self.document.state
        try:
            updated = (
                withdraw_bracket_player(state, player_index)
                if isinstance(state, TournamentState)
                else withdraw_chip_player(state, player_index)
            )
        except ValueError as error:
            self._show_warning("Could Not Withdraw Player", str(error))
            return
        name = _participant_names(state)[player_index]
        answer = self._confirm_action(
            f"Withdraw {name}?",
            self._withdrawal_description(state, updated, player_index),
            confirm_label=f"Withdraw {name}",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        candidate = TournamentDocument(
            updated, (*self.document.history, WithdrawalRecord(player_index, state))
        )
        assert self.tournament_path is not None
        if isinstance(updated, TournamentState):
            self._pending_document = candidate
            self._pending_path = self.tournament_path
            self._schedule_tables()
        else:
            self._commit_document(candidate, self.tournament_path)

    def _withdrawal_description(
        self, before: TournamentSnapshot, after: TournamentSnapshot, player_index: int
    ) -> str:
        names = _participant_names(before)
        lines = [f"{names[player_index]} will leave this tournament and will not play again."]
        if isinstance(before, ChipTournament):
            lines.append(
                f"All {before.players[player_index].chips} remaining chips will be forfeited."
            )
        lines.extend(self._withdrawal_matches(before, after))
        freed = self._active_assignments(before).keys() - self._active_assignments(after).keys()
        for identifier in sorted(freed):
            lines.append(
                f"Table {self._active_assignments(before)[identifier]} will become available."
            )
        champion = (
            champion_index(after) if isinstance(after, TournamentState) else chip_champion(after)
        )
        if champion is not None:
            lines.append(f"The tournament will finish. Winner: {names[champion]}.")
        lines.append(
            "Completed results will remain unchanged. You can reverse this using Undo Last Action."
        )
        return "\n\n".join(lines)

    @staticmethod
    def _withdrawal_matches(before: TournamentSnapshot, after: TournamentSnapshot) -> list[str]:
        names = _participant_names(before)
        if isinstance(before, TournamentState) and isinstance(after, TournamentState):
            previous = {item.match_id for item in before.progress if item.status != "in_progress"}
            changes = [
                (item.match_id, item.winner_index)
                for item in after.progress
                if item.match_id not in previous and item.status in {"forfeit", "no_contest"}
            ]
        elif isinstance(before, ChipTournament) and isinstance(after, ChipTournament):
            old = {match.identifier: match for match in before.rounds[-1].matches}
            changes = [
                (match.identifier, match.winner_index)
                for match in after.rounds[len(before.rounds) - 1].matches
                if old[match.identifier].winner_index is None
                and match.disposition in {"forfeit", "cancelled"}
            ]
        else:
            return []
        lines = [
            f"{names[winner]} will win {_display_match_id(identifier)} by forfeit."
            if winner is not None
            else f"{_display_match_id(identifier)} will close without a winner."
            for identifier, winner in changes
        ]
        return lines or [
            "The player's next opponent will advance by forfeit once the matchup is determined."
        ]

    @staticmethod
    def _active_assignments(state: TournamentSnapshot) -> dict[str, int]:
        if isinstance(state, TournamentState):
            return {
                item.match_id: item.table_number
                for item in state.progress
                if item.status == "in_progress" and item.table_number is not None
            }
        return {
            match.identifier: match.table_number
            for match in state.rounds[-1].matches
            if match.table_number is not None
        }

    @Slot()
    def _save_tournament(self) -> None:
        if self.document is None or self._pending_document or self._saving:
            return
        state = self.document.state
        tournament_format = (
            "Chip Tournament" if isinstance(state, ChipTournament) else state.draw.tournament_format
        )
        default_path = self._default_tournament_path(
            tournament_format, len(_participant_names(state))
        )
        path = self._choose_tournament_path("Save Tournament As", default_path)
        if path is None:
            return
        self._saving = True
        self._update_file_controls()
        try:
            self._write_tournament(path)
        except (OSError, ValueError) as error:
            self._show_warning("Could Not Save Tournament", str(error))
            return
        finally:
            self._saving = False
            self._update_file_controls()
        self.tournament_path = path
        self._update_file_controls()

    def _write_tournament(self, path: Path) -> None:
        assert self.document is not None
        save_document(path, self.document)

    def _confirm_overwrite(self, path: Path) -> bool:
        answer = self._confirm_action("Replace Saved Tournament?", f"Replace {path.name}?")
        return answer == QMessageBox.StandardButton.Yes

    @Slot()
    def _load_tournament(self) -> None:
        if self._pending_document or self._saving:
            return
        selected, _ = QFileDialog.getOpenFileName(
            self, "Load Tournament", "", "Tournament JSON (*.json)"
        )
        if not selected:
            return
        try:
            loaded = read_tournament_file(Path(selected))
        except (OSError, ValueError) as error:
            self._show_warning("Could Not Load Tournament", str(error))
            return
        self._schedule_generation += 1
        self.document = loaded if isinstance(loaded, TournamentDocument) else None
        self.tournament_path = Path(selected)
        state = loaded.state if isinstance(loaded, TournamentDocument) else loaded
        self.bracket_view.set_scheduling(False)
        self._restore_setup(state)
        if isinstance(state, TournamentState):
            self.bracket_view.reset_zoom()
        self._present_snapshot(state)
        self._update_file_controls()

    def _restore_setup(self, state: TournamentSnapshot) -> None:
        if isinstance(state, ChipTournament):
            self.player_entry.restore_chip_setup(
                [player.name for player in state.players],
                [player.starting_chips for player in state.players],
                state.table_count,
            )
            return
        self.player_entry.restore_setup(
            state.draw.tournament_format, state.entry_names, state.table_count
        )

    def _read_tournament(self, path: Path) -> TournamentState | ChipTournament:
        loaded = read_tournament_file(path)
        return loaded.state if isinstance(loaded, TournamentDocument) else loaded


def main() -> int:
    """Show the main menu and run the desktop application's event loop."""
    application = QApplication(sys.argv)
    application.setApplicationName("Tourney")
    application.setWindowIcon(app_window_icon())
    apply_theme(application)
    window = MainMenu()
    window.showMaximized()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
