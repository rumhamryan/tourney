"""A live chip leaderboard beside a responsive grid of round matchups."""

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QFont,
    QFontMetrics,
    QKeySequence,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from chip_recap import ChipRecapView, _winner_green
from chip_tournament import (
    ChipMatch,
    ChipTournament,
    champion_index,
    tournament_finished,
    validate_tournament,
)
from tournament_state import _timer_text
from tournament_summary import TournamentSummary
from ui_metrics import (
    BODY_POINT_SIZE,
    BUTTON_HEIGHT,
    CARD_HEIGHT,
    CARD_WIDTH,
    LAYOUT_SPACING,
    OPERATOR_DIALOG_SCALE,
    PAGE_MARGIN,
    PAGE_TITLE_POINT_SIZE,
)

_HOLD_YELLOW = "#facc15"
_HOLD_WHITE = "#ffffff"
_HOLD_BLINK_MS = 800


def _label(text: str, *, bold: bool = False) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    font = QFont()
    font.setBold(bold)
    label.setFont(font)
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    return label


def _keyboard_button(button: QPushButton) -> None:
    button.setAutoDefault(False)
    for key in [Qt.Key.Key_Return, Qt.Key.Key_Enter]:
        shortcut = QShortcut(QKeySequence(key), button)
        shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        shortcut.activated.connect(button.click)


class _ResultDialog(QDialog):
    def __init__(self, state: ChipTournament, match: ChipMatch, parent: QWidget) -> None:
        super().__init__(parent)
        self.winner_index: int | None = None
        self.setWindowTitle(f"Record Result · {match.identifier} · Table {match.table_number}")
        self.setMinimumWidth(480)
        self.winner_buttons: list[QPushButton] = []
        layout = QVBoxLayout(self)
        layout.addWidget(_label("Select the winner."))
        names = [state.players[index].name for index in match.players]
        for index, name, position in zip(
            match.players, names, ["Top player", "Bottom player"], strict=True
        ):
            label = f"{position}: {name}" if names[0] == names[1] else name
            button = self._winner_button(label, index)
            layout.addWidget(button)
            self.winner_buttons.append(button)
        self.setTabOrder(self.winner_buttons[0], self.winner_buttons[1])
        self._enlarge()

    def _enlarge(self) -> None:
        layout = self.layout()
        assert layout is not None
        original = self.sizeHint().expandedTo(self.minimumSize())
        self.setMinimumSize(
            round(original.width() * OPERATOR_DIALOG_SCALE),
            round(original.height() * OPERATOR_DIALOG_SCALE),
        )
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * OPERATOR_DIALOG_SCALE)
        self.setFont(font)
        margins = layout.contentsMargins()
        layout.setContentsMargins(
            round(margins.left() * OPERATOR_DIALOG_SCALE),
            round(margins.top() * OPERATOR_DIALOG_SCALE),
            round(margins.right() * OPERATOR_DIALOG_SCALE),
            round(margins.bottom() * OPERATOR_DIALOG_SCALE),
        )
        layout.setSpacing(round(layout.spacing() * OPERATOR_DIALOG_SCALE))
        for button in self.winner_buttons:
            button.setMinimumHeight(round(button.minimumHeight() * OPERATOR_DIALOG_SCALE))
            text = QFontMetrics(button.font()).elidedText(
                button.accessibleName(),
                Qt.TextElideMode.ElideRight,
                round(520 * OPERATOR_DIALOG_SCALE),
            )
            button.setText(text.replace("&", "&&"))

    def _winner_button(self, label: str, index: int) -> QPushButton:
        button = QPushButton()
        text = QFontMetrics(button.font()).elidedText(label, Qt.TextElideMode.ElideRight, 520)
        button.setText(text.replace("&", "&&"))
        button.setAccessibleName(label)
        button.setMinimumHeight(48)
        _keyboard_button(button)
        button.clicked.connect(lambda: self._choose(index))
        return button

    def _choose(self, index: int) -> None:
        self.winner_index = index
        self.accept()


class _ElidedLabel(QLabel):
    def __init__(self, text: str, *, bold: bool = False) -> None:
        super().__init__(text)
        self.full_text = text
        self.setTextFormat(Qt.TextFormat.PlainText)
        font = self.font()
        font.setBold(bold)
        self.setFont(font)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.setText(
            self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideRight, self.width())
        )


class _MatchCard(QPushButton):
    def __init__(
        self, state: ChipTournament, match: ChipMatch, parent: QWidget, *, historical: bool
    ) -> None:
        super().__init__(parent)
        _keyboard_button(self)
        self.held_players = self._held_players(state, match, historical=historical)
        starts = [
            value
            for index in self.held_players
            if (value := state.players[index].hold_started_at_ms) is not None
        ]
        self._hold_started_at_ms: int | None = min(starts) if starts else None
        style = (
            "QPushButton { background: palette(base); border: 2px solid white; padding: 12px; }"
            "QPushButton:focus { border: 2px solid palette(highlight); }"
        )
        if historical:
            # Keep results readable even though the buttons are disabled.
            style += f"QLabel:disabled {{ color: {self.palette().text().color().name()}; }}"
        self.setStyleSheet(style)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.addLayout(self._build_header(match))
        self.player_labels = self._build_players(state, match, layout)
        status = self._match_status(state, match, historical=historical)
        self.status_label: _ElidedLabel | None = None
        self._build_footer(match, layout, "" if historical else status)
        clickable = match.table_number is not None or bool(self.held_players)
        self.setEnabled(clickable)
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor
        )
        self.setAccessibleName(
            f"{match.identifier}, {self._badge_text_value}, "
            + " versus ".join(label.full_text for label in self.player_labels)
            + f", {status}"
        )

    @staticmethod
    def _held_players(
        state: ChipTournament, match: ChipMatch, *, historical: bool
    ) -> tuple[int, ...]:
        if (
            historical
            or match.table_number is not None
            or match.winner_index is not None
            or match.disposition == "cancelled"
        ):
            return ()
        return tuple(index for index in match.players if state.players[index].on_hold)

    def _build_header(self, match: ChipMatch) -> QHBoxLayout:
        header = QHBoxLayout()
        header.addWidget(_label(match.identifier, bold=True))
        header.addStretch()
        self._badge_text_value = self._badge_text(match)
        self.badge_label = _label(self._badge_text_value, bold=True)
        green = _winner_green(self.palette().base().color())
        if match.table_number is not None:
            self.badge_label.setStyleSheet(f"color: {green};")
        elif self.held_players:
            self.badge_label.setStyleSheet(f"color: {_HOLD_YELLOW};")
        header.addWidget(self.badge_label)
        return header

    def _build_players(
        self, state: ChipTournament, match: ChipMatch, layout: QVBoxLayout
    ) -> list[_ElidedLabel]:
        green = _winner_green(self.palette().base().color())
        labels: list[_ElidedLabel] = []
        for index in match.players:
            winner = index == match.winner_index
            label = _ElidedLabel(state.players[index].name, bold=winner)
            label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            if winner:
                label.setStyleSheet(f"color: {green};")
            labels.append(label)
            layout.addWidget(label)
        return labels

    @staticmethod
    def _badge_text(match: ChipMatch) -> str:
        if match.table_number is not None:
            return f"Table {match.table_number}"
        if match.disposition == "forfeit":
            return "Forfeit"
        if match.disposition == "cancelled":
            return "Cancelled"
        return "Final" if match.winner_index is not None else "Waiting"

    def _build_footer(self, match: ChipMatch, layout: QVBoxLayout, status: str) -> None:
        footer = QHBoxLayout()
        if status:
            self.status_label = _ElidedLabel(status)
            footer.addWidget(self.status_label, 1)
        else:
            footer.addStretch()
        self.timer_label = _label("")
        footer.addWidget(self.timer_label, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(footer)
        self._match = match
        self._refresh_timer()

    def set_hold_highlight(self, *, yellow: bool) -> None:
        if self.held_players:
            color = _HOLD_YELLOW if yellow else _HOLD_WHITE
            self.badge_label.setStyleSheet(f"color: {color};")

    def _refresh_timer(self) -> None:
        match = self._match
        if self._hold_started_at_ms is not None:
            self.timer_label.setText(_timer_text(self._hold_started_at_ms, None))
            return
        self.timer_label.setText(
            _timer_text(match.started_at_ms, match.finished_at_ms)
            if match.started_at_ms is not None
            else ""
        )

    @staticmethod
    def _match_status(state: ChipTournament, match: ChipMatch, *, historical: bool) -> str:
        if match.disposition == "forfeit" and not historical:
            loser = next(index for index in match.players if index != match.winner_index)
            return f"Forfeit · {state.players[loser].name} withdrew"
        if match.winner_index is not None:
            return f"Winner: {state.players[match.winner_index].name}"
        if match.disposition == "cancelled":
            return "Cancelled · Tournament finished"
        if match.table_number:
            return "In progress"
        if any(state.players[index].on_hold for index in match.players):
            return "On hold"
        return "Waiting for a table"


class ChipView(QWidget):
    back_requested = Signal()
    save_requested = Signal()
    result_requested = Signal(str, int)
    undo_requested = Signal()
    players_requested = Signal()
    resume_requested = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.tournament: ChipTournament | None = None
        self.read_only = False
        self.busy = False
        self.match_cards: dict[str, _MatchCard] = {}
        self._hold_yellow = True
        self._hold_blink = QTimer(self)
        self._hold_blink.timeout.connect(self._toggle_hold_color)
        self._scale = 1.0
        self._columns = 1
        self.title_label = _label("Chip Tournament", bold=True)
        self.summary_label = TournamentSummary()
        self.status_label = _label("")
        self.file_label = _label("")
        self.file_label.setWordWrap(True)
        self.status_label.setWordWrap(True)
        self.back_button = QPushButton("&Back to Menu")
        self.players_button = QPushButton("&Players…")
        self.players_button.setToolTip(
            "View players, put someone on hold, or withdraw an active participant."
        )
        self.players_button.clicked.connect(self.players_requested.emit)
        self.undo_button = QPushButton("&Undo Last Action")
        self.undo_button.setEnabled(False)
        self.undo_button.setToolTip("No recorded actions to undo yet.")
        self.undo_button.clicked.connect(self.undo_requested.emit)
        self.back_button.clicked.connect(self.back_requested.emit)
        self._build_layout()
        self._connect_keyboard()
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._refresh_timers)
        self._clock.start(250)

    def _refresh_timers(self) -> None:
        self.summary_label.refresh()
        for card in self.match_cards.values():
            card._refresh_timer()

    def _build_layout(self) -> None:
        self._layout = QVBoxLayout(self)
        self._layout.addWidget(self.title_label)
        self._layout.addWidget(self.summary_label)
        self._layout.addWidget(self.file_label)
        self._layout.addWidget(self.status_label)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self._build_leaderboard()
        self._build_matches()
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 3)
        self.splitter.setSizes([350, 1050])
        self._layout.addWidget(self.splitter, 1)
        self.recap = ChipRecapView()
        self.recap.hide()
        self._layout.addWidget(self.recap, 1)
        footer = QHBoxLayout()
        footer.addWidget(self.undo_button)
        footer.addWidget(self.players_button)
        footer.addWidget(self.back_button)
        self._layout.addLayout(footer)

    def _build_leaderboard(self) -> None:
        self.leaderboard_pane = QWidget()
        layout = QVBoxLayout(self.leaderboard_pane)
        layout.setContentsMargins(0, 0, 0, 0)
        self.leaderboard_title = _label("Leaderboard", bold=True)
        layout.addWidget(self.leaderboard_title)
        self.leaderboard = QTreeWidget()
        self.leaderboard.setAccessibleName("Current chip leaderboard")
        self.leaderboard.setColumnCount(2)
        self.leaderboard.setHeaderLabels(["Player", "Chips"])
        self.leaderboard.setRootIsDecorated(False)
        self.leaderboard.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.leaderboard.header().setStretchLastSection(False)
        self.leaderboard.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.leaderboard.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.leaderboard, 1)
        self.bye_label = _label("")
        self.bye_label.setWordWrap(True)
        layout.addWidget(self.bye_label)
        self.splitter.addWidget(self.leaderboard_pane)

    def _build_matches(self) -> None:
        pane = QWidget()
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        header.addWidget(_label("Matchups", bold=True))
        header.addStretch()
        self.round_selector = QComboBox()
        self.round_selector.setAccessibleName("Matchup round")
        self.round_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.round_selector.currentIndexChanged.connect(self._show_matches)
        header.addWidget(self.round_selector)
        layout.addLayout(header)
        self.match_scroll = QScrollArea()
        self.match_scroll.setWidgetResizable(True)
        self._match_content = QWidget()
        self._grid = QGridLayout(self._match_content)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.match_scroll.setWidget(self._match_content)
        self.match_scroll.viewport().installEventFilter(self)
        layout.addWidget(self.match_scroll, 1)
        self.splitter.addWidget(pane)

    def _connect_keyboard(self) -> None:
        for button in [self.undo_button, self.players_button, self.back_button]:
            _keyboard_button(button)
        self.save_action = QAction("Save As…", self)
        self.save_action.setShortcut(QKeySequence(QKeySequence.StandardKey.SaveAs))
        self.save_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.save_action.triggered.connect(self.save_requested.emit)
        self.addAction(self.save_action)
        undo = QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), self)
        undo.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo.activated.connect(self.undo_button.click)

    def _apply_scale(self, scale: float) -> None:
        self._scale = scale
        font = QFont(self.font())
        font.setPointSizeF(BODY_POINT_SIZE * scale)
        self.setFont(font)
        font.setPointSizeF(PAGE_TITLE_POINT_SIZE * scale)
        font.setBold(True)
        self.title_label.setFont(font)
        margin = round(PAGE_MARGIN * scale)
        self._layout.setContentsMargins(margin, margin, margin, margin)
        self._layout.setSpacing(round(LAYOUT_SPACING * scale))
        self.leaderboard_pane.setMinimumWidth(round(240 * scale))
        self.leaderboard_title.setMinimumHeight(self.round_selector.sizeHint().height())
        self.match_scroll.setMinimumWidth(round(400 * scale))
        for button in [self.undo_button, self.players_button, self.back_button]:
            button.setMinimumHeight(round(BUTTON_HEIGHT * scale))
        for card in self.match_cards.values():
            card.setMinimumWidth(round(CARD_WIDTH * scale))
            card.setFixedHeight(round(CARD_HEIGHT * scale))
            for label in card.findChildren(QLabel):
                label_font = QFont(label.font())
                label_font.setPointSizeF(BODY_POINT_SIZE * scale)
                label.setFont(label_font)
        self._reflow()

    def show_tournament(self, state: ChipTournament) -> None:
        """Update live standings and open the current round of matchups."""
        validate_tournament(state)
        self.tournament = state
        round_ = state.rounds[-1]
        finished = tournament_finished(state)
        summary_type = "Chip Tournament" if finished else f"Current round {round_.number}"
        self.summary_label.set_event(
            summary_type,
            len(state.players),
            state.table_count,
            matches=(match for group in state.rounds for match in group.matches),
            finished=finished,
        )
        self.status_label.setText(self._status_text(state))
        self._show_leaderboard(state)
        with QSignalBlocker(self.round_selector):
            self.round_selector.clear()
            self.round_selector.addItem(f"Round {round_.number} (current)")
            for previous in reversed(state.rounds[:-1]):
                self.round_selector.addItem(f"Round {previous.number}")
            self.round_selector.setEnabled(len(state.rounds) > 1)
        self._show_matches(0, preserve_scroll=True)
        self.splitter.setVisible(not finished)
        self.recap.setVisible(finished)
        self.status_label.setVisible(not finished)
        if finished:
            self.recap.show_tournament(state)

    @staticmethod
    def _status_text(state: ChipTournament) -> str:
        champion = champion_index(state)
        if champion is not None:
            return f"Winner: {state.players[champion].name}"
        remaining = sum(player.chips > 0 for player in state.players)
        held = sum(player.on_hold for player in state.players)
        if not held:
            return f"{remaining} players remaining"
        active = any(match.table_number is not None for match in state.rounds[-1].matches)
        if active:
            return f"{remaining} players remaining · {held} on hold"
        noun = "player" if held == 1 else "players"
        return f"{remaining} players remaining · Waiting on {held} {noun} on hold"

    def _show_leaderboard(self, state: ChipTournament) -> None:
        self.leaderboard.clear()
        ordered = sorted(range(len(state.players)), key=lambda index: -state.players[index].chips)
        for index in ordered:
            player = state.players[index]
            if player.withdrawn_round is not None:
                name = f"{player.name} · Withdrawn"
            elif player.chips == 0:
                name = f"{player.name} · Eliminated"
            elif player.on_hold:
                name = f"{player.name} · On hold"
            else:
                name = player.name
            item = QTreeWidgetItem([name, str(player.chips)])
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if player.chips == 0:
                brush = self.palette().placeholderText()
                item.setForeground(0, brush)
                item.setForeground(1, brush)
            self.leaderboard.addTopLevelItem(item)

    def _show_matches(self, index: int, *, preserve_scroll: bool = False) -> None:
        state = self.tournament
        if state is None or index < 0:
            return
        round_ = state.rounds[-1 - index]
        current = index == 0
        self.match_scroll.setAccessibleName(f"Round {round_.number} matchups")
        bye = round_.bye_index
        bye_title = "Bye this round" if current else f"Round {round_.number} bye"
        self.bye_label.setText(f"{bye_title}: {state.players[bye].name}" if bye is not None else "")
        position = self.match_scroll.verticalScrollBar().value() if preserve_scroll else 0
        for card in self.match_cards.values():
            self._grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.match_cards.clear()
        for match in round_.matches:
            if current and match.winner_index is not None and match.disposition != "forfeit":
                continue
            card = _MatchCard(state, match, self._match_content, historical=not current)
            if current:
                self._connect_card(card, match)
            self.match_cards[match.identifier] = card
        self._sync_hold_blink()
        self._apply_scale(self._scale)
        self.match_scroll.verticalScrollBar().setValue(position)

    def _connect_card(self, card: _MatchCard, match: ChipMatch) -> None:
        editable = not self.read_only and not self.busy
        if card.held_players:
            card.setEnabled(editable)
            card.setCursor(
                Qt.CursorShape.PointingHandCursor if editable else Qt.CursorShape.ArrowCursor
            )
            card.clicked.connect(
                lambda checked=False, players=card.held_players: self._request_resume(players)
            )
            return
        card.setEnabled(match.table_number is not None and editable)
        card.clicked.connect(
            lambda checked=False, identifier=match.identifier: self._open_result(identifier)
        )

    def _request_resume(self, players: tuple[int, ...]) -> None:
        if self.tournament is None or self.read_only or self.busy or not players:
            return
        self.resume_requested.emit(players)

    def _sync_hold_blink(self) -> None:
        if any(card.held_players for card in self.match_cards.values()):
            self._hold_yellow = True
            self._apply_hold_color()
            if not self._hold_blink.isActive():
                self._hold_blink.start(_HOLD_BLINK_MS)
        else:
            self._hold_blink.stop()

    def _toggle_hold_color(self) -> None:
        self._hold_yellow = not self._hold_yellow
        self._apply_hold_color()

    def _apply_hold_color(self) -> None:
        for card in self.match_cards.values():
            card.set_hold_highlight(yellow=self._hold_yellow)

    def _reflow(self) -> None:
        if not hasattr(self, "match_scroll"):
            return
        spacing = round(LAYOUT_SPACING * self._scale)
        columns = max(
            1, self.match_scroll.viewport().width() // (round(CARD_WIDTH * self._scale) + spacing)
        )
        for column in range(max(columns, self._columns)):
            self._grid.setColumnStretch(column, int(column < columns))
        self._columns = columns
        self._grid.setSpacing(spacing)
        for index, card in enumerate(self.match_cards.values()):
            self._grid.addWidget(card, index // columns, index % columns)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.match_scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._reflow()
        return super().eventFilter(watched, event)

    def _open_result(self, identifier: str) -> None:
        if self.tournament is None or self.read_only or self.busy:
            return
        match = next(
            (
                match
                for match in self.tournament.rounds[-1].matches
                if match.identifier == identifier
            ),
            None,
        )
        if match is None or match.table_number is None or match.winner_index is not None:
            return
        dialog = _ResultDialog(self.tournament, match, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            assert dialog.winner_index is not None
            self.result_requested.emit(match.identifier, dialog.winner_index)
        dialog.deleteLater()
