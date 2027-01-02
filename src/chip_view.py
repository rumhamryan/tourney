"""A live chip leaderboard beside a responsive grid of round matchups."""

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPen,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from chip_recap import ChipRecapView, _duration, _PlayersDelegate
from chip_tournament import (
    ChipMatch,
    ChipTournament,
    champion_index,
    tournament_finished,
    validate_tournament,
)
from match_card import (
    HOLD_BLINK_MS,
    BadgeKind,
    MatchCard,
    MatchCardData,
    MatchCardSlot,
    card_label,
    configure_keyboard_button,
    forfeit_red,
    muted_text,
)
from modal_overlay import WinnerOverlay
from theme import THEME
from tournament_summary import TournamentSummary
from ui_metrics import (
    BODY_POINT_SIZE,
    BUTTON_HEIGHT,
    CHIP_CARD_WIDTH,
    LAYOUT_SPACING,
    PAGE_MARGIN,
    PAGE_TITLE_POINT_SIZE,
)
from ui_widgets import (
    FooterToolbar,
    PillBadge,
    ShortcutButton,
    SurfacePanel,
    ThemedComboBox,
    TournamentHeader,
)

_MAX_WIDGET_HEIGHT = 16_777_215
_COMPLETED_TOP_MARGIN = 6
_LEADERBOARD_ROW_HEIGHT = 38

_RANK_ROLE = Qt.ItemDataRole.UserRole + 1
_CHIPS_ROLE = Qt.ItemDataRole.UserRole + 2
_LEADER_ROLE = Qt.ItemDataRole.UserRole + 3
_STATUS_ROLE = Qt.ItemDataRole.UserRole + 4
_RAW_NAME_ROLE = Qt.ItemDataRole.UserRole + 5

_GOLD_PILL_BG = QColor(234, 179, 8, 36)
_GOLD_PILL_BORDER = QColor(234, 179, 8, 90)
_HOLD_PILL_BG = QColor(250, 204, 21, 33)
_DANGER_PILL_BG = QColor(248, 113, 113, 33)

_STATUS_BADGES: dict[str, tuple[str, QColor, str]] = {
    "hold": ("Hold", _HOLD_PILL_BG, THEME.hold_accent),
    "eliminated": ("Out", _DANGER_PILL_BG, THEME.forfeit_red),
    "withdrawn": ("Withdrawn", _DANGER_PILL_BG, THEME.forfeit_red),
    "bye": ("Bye", QColor(THEME.button_bg), THEME.text_muted),
}


class _ResultDialog(WinnerOverlay):
    def __init__(self, state: ChipTournament, match: ChipMatch, parent: QWidget) -> None:
        names = [state.players[index].name for index in match.players]
        labels = [
            f"{position}: {name}" if names[0] == names[1] else name
            for name, position in zip(names, ("Top player", "Bottom player"), strict=True)
        ]
        super().__init__(
            match_label=match.identifier,
            table_number=match.table_number,
            choices=((labels[0], match.players[0]), (labels[1], match.players[1])),
            parent=parent,
        )

    @property
    def winner_index(self) -> int | None:
        return self.selected_player


class _LeaderboardDelegate(QStyledItemDelegate):
    """Paint ranked player rows with status mini-pills and leader-highlighted chip badges."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        if option.widget is None:
            super().paint(painter, option, index)
            return
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        item.text = ""
        option.widget.style().drawControl(
            QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if index.column() == 0:
            self._paint_player(painter, item, index)
        else:
            self._paint_chips(painter, item, index)
        painter.restore()

    def _paint_player(
        self,
        painter: QPainter,
        item: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        rank = index.data(_RANK_ROLE)
        raw_name = index.data(_RAW_NAME_ROLE) or ""
        status = index.data(_STATUS_ROLE) or "active"
        inactive = status in {"eliminated", "withdrawn"}

        rect = item.rect.adjusted(10, 0, -6, 0)
        rank_font = QFont(item.font)
        rank_font.setPointSizeF(max(9.0, item.font.pointSizeF() * 0.78))
        rank_w = max(20, QFontMetrics(rank_font).horizontalAdvance("64") + 4)
        painter.setFont(rank_font)
        painter.setPen(QColor(THEME.text_dim))
        painter.drawText(
            rect.adjusted(0, 0, -(rect.width() - rank_w), 0),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            str(rank) if rank is not None else "",
        )

        badge_spec = _STATUS_BADGES.get(status)
        badge_w = self._measure_badge(item.font, badge_spec[0]) if badge_spec else 0
        name_x = rect.left() + rank_w + 10
        avail_w = max(0, rect.right() - name_x - (badge_w + 8 if badge_w else 0))

        name_font = QFont(item.font)
        name_font.setStrikeOut(inactive)
        metrics = QFontMetrics(name_font)
        elided = metrics.elidedText(str(raw_name), Qt.TextElideMode.ElideRight, avail_w)
        painter.setFont(name_font)
        painter.setPen(QColor(THEME.text_dim if inactive else THEME.text))
        painter.drawText(
            QRectF(float(name_x), float(rect.top()), float(avail_w), float(rect.height())),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided,
        )

        if badge_spec:
            pill_x = name_x + metrics.horizontalAdvance(elided) + 8
            self._draw_status_badge(painter, item.font, pill_x, rect, badge_spec)

    @staticmethod
    def _measure_badge(base_font: QFont, text: str) -> int:
        font = QFont(base_font)
        font.setPointSizeF(max(8.5, base_font.pointSizeF() * 0.70))
        font.setBold(True)
        return QFontMetrics(font).horizontalAdvance(text) + 12

    @staticmethod
    def _draw_status_badge(
        painter: QPainter,
        base_font: QFont,
        x: int,
        rect: object,
        spec: tuple[str, QColor, str],
    ) -> None:
        assert isinstance(rect, QRectF) or hasattr(rect, "center")
        label, fill, fg = spec
        font = QFont(base_font)
        font.setPointSizeF(max(8.5, base_font.pointSizeF() * 0.70))
        font.setBold(True)
        metrics = QFontMetrics(font)
        pill_w = float(metrics.horizontalAdvance(label) + 12)
        pill_h = float(metrics.height() + 4)
        cy = float(rect.center().y())
        pill_rect = QRectF(float(x), cy - pill_h / 2.0, pill_w, pill_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(pill_rect, 4.0, 4.0)
        painter.setFont(font)
        painter.setPen(QColor(fg))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, label)

    @staticmethod
    def _paint_chips(
        painter: QPainter,
        item: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        chips = index.data(_CHIPS_ROLE)
        is_leader = bool(index.data(_LEADER_ROLE))
        text = str(chips) if chips is not None else "0"
        chip_font = QFont(item.font)
        chip_font.setBold(True)
        chip_font.setPointSizeF(max(9.0, item.font.pointSizeF() * 0.80))
        metrics = QFontMetrics(chip_font)
        pill_w = float(max(30, metrics.horizontalAdvance(text) + 16))
        pill_h = float(metrics.height() + 6)
        pill_rect = QRectF(
            float(item.rect.right() - 10) - pill_w,
            float(item.rect.center().y()) - pill_h / 2.0,
            pill_w,
            pill_h,
        )
        if not chips:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(THEME.border), 1.0))
            fg = THEME.text_dim
        elif is_leader:
            painter.setBrush(_GOLD_PILL_BG)
            painter.setPen(QPen(_GOLD_PILL_BORDER, 1.0))
            fg = THEME.gold
        else:
            painter.setBrush(QColor(THEME.button_bg))
            painter.setPen(QPen(QColor(THEME.border), 1.0))
            fg = THEME.text
        painter.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)
        painter.setFont(chip_font)
        painter.setPen(QColor(fg))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, text)


def _chip_held_players(state: ChipTournament, match: ChipMatch) -> tuple[int, ...]:
    if match.table_number is not None:
        return ()
    return tuple(index for index in match.players if state.players[index].on_hold)


def _chip_badge(match: ChipMatch, *, held: bool) -> tuple[str, BadgeKind]:
    if match.table_number is not None:
        return f"Table {match.table_number}", "active"
    if held:
        return "On Hold", "hold"
    return "Waiting", "default"


def _chip_match_status(state: ChipTournament, match: ChipMatch) -> str:
    if match.table_number:
        return "In progress"
    if any(state.players[index].on_hold for index in match.players):
        return "On hold"
    return "Waiting for a table"


def _chip_card_data(state: ChipTournament, match: ChipMatch) -> MatchCardData:
    held_players = _chip_held_players(state, match)
    hold_starts = [
        value
        for index in held_players
        if (value := state.players[index].hold_started_at_ms) is not None
    ]
    started_at_ms = min(hold_starts) if hold_starts else match.started_at_ms
    badge, badge_kind = _chip_badge(match, held=bool(held_players))
    first, second = match.players
    slots = (MatchCardSlot(state.players[first].name), MatchCardSlot(state.players[second].name))
    return MatchCardData(
        identifier=match.identifier,
        players=slots,
        badge=badge,
        badge_kind=badge_kind,
        accessible_status=_chip_match_status(state, match),
        started_at_ms=started_at_ms,
        finished_at_ms=None,
        clickable=match.table_number is not None or bool(held_players),
        muted=False,
        finalized=False,
        held_players=held_players,
    )


def _is_completed_match(match: ChipMatch) -> bool:
    return match.winner_index is not None or match.disposition in {"forfeit", "cancelled"}


def _sort_completed(
    completed: list[tuple[int, ChipMatch]], *, newest_first: bool
) -> list[ChipMatch]:
    if newest_first:
        ordered = sorted(
            completed,
            key=lambda entry: (
                entry[1].finished_at_ms is not None,
                entry[1].finished_at_ms if entry[1].finished_at_ms is not None else -1,
                entry[0],
            ),
            reverse=True,
        )
    else:
        ordered = sorted(
            completed,
            key=lambda entry: (
                entry[1].finished_at_ms is None,
                entry[1].finished_at_ms if entry[1].finished_at_ms is not None else 0,
                entry[0],
            ),
        )
    return [match for _, match in ordered]


def _completed_duration(match: ChipMatch) -> str:
    if match.started_at_ms is None or match.finished_at_ms is None:
        return "—"
    return _duration(match.finished_at_ms - match.started_at_ms)


def _completed_row(state: ChipTournament, match: ChipMatch, base: QColor) -> QTreeWidgetItem:
    first, second = match.players
    names = [state.players[first].name, state.players[second].name]
    players_text = f"{names[0]} vs {names[1]}"
    winner_pos = 0 if match.winner_index == first else 1 if match.winner_index == second else None
    forfeit = match.disposition in {"forfeit", "cancelled"}
    result_text = "Forfeit" if forfeit else "Complete"
    item = QTreeWidgetItem(
        [match.identifier, players_text, result_text, _completed_duration(match)]
    )
    item.setData(1, Qt.ItemDataRole.UserRole, (names, winner_pos))
    summary = (
        f"{players_text}, winner: {names[winner_pos]}" if winner_pos is not None else players_text
    )
    item.setData(1, Qt.ItemDataRole.AccessibleTextRole, summary)
    item.setTextAlignment(3, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    grey = QColor(muted_text(base))
    item.setForeground(2, QColor(forfeit_red(base)) if forfeit else grey)
    item.setForeground(3, grey)
    return item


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
        self.match_cards: dict[str, MatchCard] = {}
        self._hold_yellow = True
        self._hold_blink = QTimer(self)
        self._hold_blink.timeout.connect(self._toggle_hold_color)
        self._scale = 1.0
        self._columns = 1
        self._row_height = round(_LEADERBOARD_ROW_HEIGHT * 0.75)

        self.header = TournamentHeader("Chip Tournament")
        self.title_label = self.header.title_label
        self.file_label = self.header.file_label
        self.summary_label = TournamentSummary()
        self.summary_label.hide()
        self.status_label = card_label("")
        self.status_label.hide()

        self._build_action_buttons()
        self._build_layout()
        self._connect_keyboard()
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._refresh_timers)
        self._clock.start(250)

    def _build_action_buttons(self) -> None:
        self.undo_button = ShortcutButton("&Undo Last Action", "Ctrl+Z")
        self.undo_button.setEnabled(False)
        self.undo_button.setToolTip("No recorded actions to undo yet.")
        self.undo_button.clicked.connect(self.undo_requested.emit)
        self.players_button = QPushButton("&Players…")
        self.players_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.players_button.setToolTip(
            "View players, put someone on hold, or withdraw an active participant."
        )
        self.players_button.clicked.connect(self.players_requested.emit)
        self.back_button = QPushButton("&Back to Menu")
        self.back_button.setObjectName("ghostButton")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self.back_requested.emit)

    def _refresh_timers(self) -> None:
        self.summary_label.refresh()
        self.header.duration_chip.set_value(self.summary_label.duration_text())
        for card in self.match_cards.values():
            card.refresh_timer()

    def _build_layout(self) -> None:
        self._layout = QVBoxLayout(self)
        self._layout.addWidget(self.header)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self._build_leaderboard()
        self._build_matches()
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 4)
        self.splitter.setSizes([300, 1200])
        self._layout.addWidget(self.splitter, 1)
        self.recap = ChipRecapView()
        self.recap.hide()
        self._layout.addWidget(self.recap, 1)
        self.footer = FooterToolbar()
        self.footer.left_layout.addWidget(self.undo_button)
        self.footer.left_layout.addWidget(self.players_button)
        self.footer.right_layout.addWidget(self.back_button)
        self._layout.addWidget(self.footer)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)

    def _build_leaderboard(self) -> None:
        self.leaderboard_pane = SurfacePanel("Leaderboard", right_text="Chips")
        self.leaderboard = QTreeWidget()
        self.leaderboard.setObjectName("surfaceTree")
        self.leaderboard.setAccessibleName("Current chip leaderboard")
        self.leaderboard.setColumnCount(2)
        self.leaderboard.setHeaderLabels(["Player", "Chips"])
        self.leaderboard.setHeaderHidden(True)
        self.leaderboard.setRootIsDecorated(False)
        self.leaderboard.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.leaderboard.header().setStretchLastSection(False)
        self.leaderboard.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.leaderboard.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.leaderboard.setItemDelegate(_LeaderboardDelegate(self.leaderboard))
        self.leaderboard_pane.body_layout.addWidget(self.leaderboard, 1)

        self._bye_footer = QFrame()
        self._bye_footer.setObjectName("surfaceFooter")
        bye_layout = QHBoxLayout(self._bye_footer)
        bye_layout.setContentsMargins(14, 9, 14, 9)
        self.bye_label = card_label("")
        self.bye_label.setObjectName("subtitleLabel")
        self.bye_label.setWordWrap(True)
        bye_layout.addWidget(self.bye_label, 1)
        self._bye_footer.hide()
        self.leaderboard_pane.body_layout.addWidget(self._bye_footer)
        self.splitter.addWidget(self.leaderboard_pane)

    def _build_matches(self) -> None:
        pane = QWidget()
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(10)
        layout.addLayout(self._build_matches_header())
        self.match_splitter = QSplitter(Qt.Orientation.Vertical)
        self.match_splitter.setChildrenCollapsible(False)
        self.match_scroll = QScrollArea()
        self.match_scroll.setWidgetResizable(True)
        self._match_content = QWidget()
        self._grid = QGridLayout(self._match_content)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.match_scroll.setWidget(self._match_content)
        self.match_scroll.viewport().installEventFilter(self)
        self.match_splitter.addWidget(self.match_scroll)
        self._build_completed_pane()
        self.match_splitter.addWidget(self.completed_pane)
        self.match_splitter.setStretchFactor(0, 3)
        self.match_splitter.setStretchFactor(1, 1)
        layout.addWidget(self.match_splitter, 1)
        self.splitter.addWidget(pane)

    def _build_matches_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)
        matchups_heading = card_label("Matchups", bold=True)
        matchups_heading.setObjectName("sectionHeading")
        header.addWidget(matchups_heading)
        self._remaining_pill = PillBadge("", "neutral")
        self._remaining_pill.hide()
        header.addWidget(self._remaining_pill)
        header.addStretch()
        self.round_selector = ThemedComboBox()
        self.round_selector.setAccessibleName("Matchup round")
        self.round_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.round_selector.currentIndexChanged.connect(self._show_matches)
        header.addWidget(self.round_selector)
        return header

    def _build_completed_pane(self) -> None:
        self._showing_current = True
        self._completed_collapsed = False
        self._completed_panel_height: int | None = None
        self._current_newest_first = True
        self._previous_newest_first = False
        self._completed_matches: list[tuple[int, ChipMatch]] = []
        self.completed_pane = SurfacePanel()
        self._completed_layout = self.completed_pane.body_layout
        self._completed_layout.setContentsMargins(0, 0, 0, 0)
        self._completed_layout.setSpacing(0)
        self._completed_header_bar = QFrame()
        self._completed_header_bar.setObjectName("surfaceHeader")
        self._completed_header_bar.setLayout(self._build_completed_header())
        self._completed_layout.addWidget(self._completed_header_bar)
        self.completed_table = self._build_completed_table()
        self._completed_layout.addWidget(self.completed_table, 1)
        self.completed_pane.hide()

    def _build_completed_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setContentsMargins(12, 6, 12, 6)
        header.setSpacing(8)
        self.completed_toggle = QPushButton()
        self.completed_toggle.setObjectName("completedToggle")
        self.completed_toggle.setFlat(True)
        self.completed_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.completed_toggle.clicked.connect(self._toggle_completed_pane)
        header.addWidget(self.completed_toggle)
        self.completed_heading = card_label("", bold=True)
        self.completed_heading.setObjectName("sectionHeading")
        self.completed_heading.hide()
        header.addWidget(self.completed_heading)
        header.addStretch(1)
        self.completed_sort = ThemedComboBox()
        self.completed_sort.setAccessibleName("Completed match sort order")
        self.completed_sort.setToolTip("Sort completed matches by finish time.")
        self.completed_sort.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.completed_sort.addItems(["Newest first", "Oldest first"])
        self.completed_sort.currentIndexChanged.connect(self._on_completed_sort_changed)
        header.addWidget(self.completed_sort)
        return header

    @staticmethod
    def _build_completed_table() -> QTreeWidget:
        table = QTreeWidget()
        table.setObjectName("surfaceTree")
        table.setAccessibleName("Completed matches this round")
        table.setColumnCount(4)
        table.setHeaderLabels(["Match", "Players", "Result", "Duration"])
        table.setRootIsDecorated(False)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setItemDelegateForColumn(1, _PlayersDelegate(table))
        header = table.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        return table

    def _connect_keyboard(self) -> None:
        for button in [
            self.undo_button,
            self.players_button,
            self.back_button,
            self.completed_toggle,
        ]:
            configure_keyboard_button(button)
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
        title_font = QFont(font)
        title_font.setPointSizeF(PAGE_TITLE_POINT_SIZE * scale)
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        margin = round(PAGE_MARGIN * scale)
        self._layout.setContentsMargins(margin, margin, margin, margin)
        self._layout.setSpacing(round(LAYOUT_SPACING * scale))
        self.leaderboard_pane.setMinimumWidth(round(230 * scale))
        self.match_scroll.setMinimumWidth(round(360 * scale))
        btn_h = round(BUTTON_HEIGHT * scale * 0.85)
        for button in (self.undo_button, self.players_button, self.back_button):
            button.setMinimumHeight(btn_h)
        completed_font = QFont(font)
        completed_font.setBold(True)
        self.completed_toggle.setFont(completed_font)
        self.completed_heading.setFont(completed_font)
        self.completed_table.setMinimumHeight(round(100 * scale))
        self._row_height = round(_LEADERBOARD_ROW_HEIGHT * scale)
        self._size_leaderboard_rows()
        if self._showing_current and self._completed_collapsed:
            self.completed_pane.setMaximumHeight(self._collapsed_completed_height())
        for card in self.match_cards.values():
            card.apply_scale(scale, card_width=CHIP_CARD_WIDTH)
        self._reflow()

    def _size_leaderboard_rows(self) -> None:
        for row in range(self.leaderboard.topLevelItemCount()):
            item = self.leaderboard.topLevelItem(row)
            if item is not None:
                item.setSizeHint(0, QSize(0, self._row_height))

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
        self._update_header_chips(state, finished=finished)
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
        if finished:
            self.recap.show_tournament(state)

    def _update_header_chips(self, state: ChipTournament, *, finished: bool) -> None:
        round_ = state.rounds[-1]
        total = len(state.players)
        remaining = sum(player.chips > 0 for player in state.players)
        held = sum(player.on_hold for player in state.players)
        if finished:
            self.header.set_primary_pill("Final Results", "gold")
            self.header.set_hold_pill("")
            self.header.players_chip.set_value(str(total))
            self.header.tables_chip.set_value(str(state.table_count))
        else:
            self.header.set_primary_pill(f"Round {round_.number}", "accent")
            noun = "player" if held == 1 else "players"
            self.header.set_hold_pill(f"{held} {noun} on hold" if held else "")
            self.header.players_chip.set_value(f"{remaining} / {total}")
            active_tables = sum(match.table_number is not None for match in round_.matches)
            self.header.tables_chip.set_value(f"{active_tables} / {state.table_count}")
        self.header.duration_chip.set_value(self.summary_label.duration_text())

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
        max_chips = max((player.chips for player in state.players), default=0)
        current_bye = state.rounds[-1].bye_index
        for rank, index in enumerate(ordered, 1):
            player = state.players[index]
            if player.withdrawn_round is not None:
                name, status = f"{player.name} · Withdrawn", "withdrawn"
            elif player.chips == 0:
                name, status = f"{player.name} · Eliminated", "eliminated"
            elif player.on_hold:
                name, status = f"{player.name} · On hold", "hold"
            elif index == current_bye:
                name, status = player.name, "bye"
            else:
                name, status = player.name, "active"
            item = QTreeWidgetItem([name, str(player.chips)])
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setData(0, _RANK_ROLE, rank)
            item.setData(0, _RAW_NAME_ROLE, player.name)
            item.setData(0, _STATUS_ROLE, status)
            item.setData(1, _CHIPS_ROLE, player.chips)
            item.setData(1, _LEADER_ROLE, player.chips > 0 and player.chips == max_chips)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if player.chips == 0:
                brush = self.palette().placeholderText()
                item.setForeground(0, brush)
                item.setForeground(1, brush)
            self.leaderboard.addTopLevelItem(item)
        self._size_leaderboard_rows()

    def _show_matches(self, index: int, *, preserve_scroll: bool = False) -> None:
        state = self.tournament
        if state is None or index < 0:
            return
        round_ = state.rounds[-1 - index]
        current = index == 0
        self.match_scroll.setAccessibleName(f"Round {round_.number} matchups")
        bye = round_.bye_index
        bye_title = "Bye this round" if current else f"Round {round_.number} bye"
        bye_text = f"{bye_title}: {state.players[bye].name}" if bye is not None else ""
        self.bye_label.setText(bye_text)
        self._bye_footer.setVisible(bool(bye_text))
        position = self.match_scroll.verticalScrollBar().value() if preserve_scroll else 0
        for card in self.match_cards.values():
            self._grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.match_cards.clear()
        self._showing_current = current
        completed: list[tuple[int, ChipMatch]] = []
        for match_position, match in enumerate(round_.matches):
            if not current or _is_completed_match(match):
                completed.append((match_position, match))
                continue
            card = MatchCard(
                _chip_card_data(state, match), self._match_content, palette=self.palette()
            )
            self._connect_card(card, match)
            self.match_cards[match.identifier] = card
        active_count = len(self.match_cards)
        self._remaining_pill.setText(f"{active_count} remaining")
        self._remaining_pill.setVisible(current and active_count > 0)
        self._populate_completed(state, completed, round_number=round_.number, current=current)
        self._sync_hold_blink()
        self._apply_scale(self._scale)
        self.match_scroll.verticalScrollBar().setValue(position)

    def _populate_completed(
        self,
        state: ChipTournament,
        completed: list[tuple[int, ChipMatch]],
        *,
        round_number: int,
        current: bool,
    ) -> None:
        was_visible = not self.completed_pane.isHidden()
        was_scroll_visible = not self.match_scroll.isHidden()
        self._completed_matches = completed
        self._render_completed_rows(state)
        self.match_scroll.setVisible(current)
        visible = bool(completed)
        self._sync_completed_chrome(round_number, len(completed), current=current)
        self.completed_pane.setVisible(visible)
        if (
            current
            and visible
            and not self._completed_collapsed
            and (not was_visible or not was_scroll_visible)
        ):
            self._restore_completed_splitter()

    def _render_completed_rows(self, state: ChipTournament) -> None:
        newest_first = (
            self._current_newest_first if self._showing_current else self._previous_newest_first
        )
        self.completed_table.clear()
        base = self.palette().base().color()
        for match in _sort_completed(self._completed_matches, newest_first=newest_first):
            self.completed_table.addTopLevelItem(_completed_row(state, match, base))
        self.completed_table.verticalScrollBar().setValue(0)

    def _on_completed_sort_changed(self, index: int) -> None:
        newest_first = index == 0
        if self._showing_current:
            self._current_newest_first = newest_first
        else:
            self._previous_newest_first = newest_first
        if self.tournament is not None:
            self._render_completed_rows(self.tournament)

    def _sync_completed_chrome(self, round_number: int, count: int, *, current: bool) -> None:
        self.completed_toggle.setVisible(current)
        self.completed_heading.setVisible(not current)
        newest_first = self._current_newest_first if current else self._previous_newest_first
        with QSignalBlocker(self.completed_sort):
            self.completed_sort.setCurrentIndex(0 if newest_first else 1)
        self.completed_sort.setVisible(not (current and self._completed_collapsed))
        if current:
            self.completed_table.setAccessibleName("Completed matches this round")
            self._sync_completed_toggle(count)
            self.completed_table.setVisible(not self._completed_collapsed)
            self.completed_pane.setMaximumHeight(
                self._collapsed_completed_height()
                if self._completed_collapsed
                else _MAX_WIDGET_HEIGHT
            )
            return
        self.completed_table.setAccessibleName(f"Round {round_number} completed matches")
        self.completed_heading.setText(f"Completed in Round {round_number} ({count})")
        self.completed_table.setVisible(True)
        self.completed_pane.setMaximumHeight(_MAX_WIDGET_HEIGHT)

    def _collapsed_completed_height(self) -> int:
        return self._completed_header_bar.sizeHint().height() + 2

    def _sync_completed_toggle(self, count: int) -> None:
        arrow = "▸" if self._completed_collapsed else "▾"
        self.completed_toggle.setText(f"{arrow}  Completed this round ({count})")
        state_word = "collapsed" if self._completed_collapsed else "expanded"
        self.completed_toggle.setAccessibleName(f"Completed this round, {count}, {state_word}")
        action = "Show" if self._completed_collapsed else "Hide"
        self.completed_toggle.setToolTip(f"{action} completed matches for this round.")

    def _restore_completed_splitter(self) -> None:
        total = self.match_splitter.height()
        if total <= 0:
            return
        bottom = self._completed_panel_height or max(round(200 * self._scale), total // 3)
        bottom = min(bottom, max(1, total - round(160 * self._scale)))
        self.match_splitter.setSizes([max(1, total - bottom), bottom])

    def _toggle_completed_pane(self) -> None:
        if not self._completed_collapsed:
            height = self.completed_pane.height()
            if height > self._collapsed_completed_height() + 20:
                self._completed_panel_height = height
            self._completed_collapsed = True
            self.completed_table.hide()
            self.completed_sort.hide()
            self.completed_pane.setMaximumHeight(self._collapsed_completed_height())
        else:
            self._completed_collapsed = False
            self.completed_pane.setMaximumHeight(_MAX_WIDGET_HEIGHT)
            self.completed_sort.show()
            self.completed_table.show()
            self._restore_completed_splitter()
        self._sync_completed_toggle(self.completed_table.topLevelItemCount())

    def _connect_card(self, card: MatchCard, match: ChipMatch) -> None:
        if card.held_players:
            card.clicked.connect(
                lambda checked=False, players=card.held_players: self._request_resume(players)
            )
        else:
            card.clicked.connect(
                lambda checked=False, identifier=match.identifier: self._open_result(identifier)
            )
        card.set_interactive(card.clickable and not self.read_only and not self.busy)

    def sync_card_interactivity(self, *, editable: bool) -> None:
        """Enable or disable card actions to match the current editing state."""
        for card in self.match_cards.values():
            card.set_interactive(editable and card.clickable)

    def _request_resume(self, players: tuple[int, ...]) -> None:
        if self.tournament is None or self.read_only or self.busy or not players:
            return
        self.resume_requested.emit(players)

    def _sync_hold_blink(self) -> None:
        if any(card.held_players for card in self.match_cards.values()):
            self._hold_yellow = True
            self._apply_hold_color()
            if not self._hold_blink.isActive():
                self._hold_blink.start(HOLD_BLINK_MS)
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
            1,
            self.match_scroll.viewport().width()
            // (round(CHIP_CARD_WIDTH * self._scale) + spacing),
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
