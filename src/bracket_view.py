"""Display tournament progress and collect results for active matches."""

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QResizeEvent,
    QShortcut,
    QTransform,
)
from PySide6.QtWidgets import (
    QDialog,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSceneMouseEvent,
    QGraphicsTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from bracket_preview import Draw, PreviewMatch, Source, _display_match_id
from bracket_recap import BracketRecapView
from chip_recap import _winner_green
from tournament_state import (
    _MAX_TABLES,
    MatchProgress,
    Outcome,
    TournamentState,
    _resolve,
    _timer_text,
    champion_index,
    hold_start_ms,
    match_players,
    resolved_outcomes,
    tournament_finished,
    validate_tournament,
)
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

_COLUMN_STEP = 460
_ROW_STEP = 204
_TIMER_WIDTH = 120
_LINE_WIDTH = 2.0
_HOLD_YELLOW = "#facc15"
_HOLD_WHITE = "#ffffff"
_HOLD_BLINK_MS = 800
_MIN_ZOOM = 25
_MAX_ZOOM = 200
_DEFAULT_ZOOM = 100
_ZOOM_STEP = 5


class _BracketHeading(QWidget):
    """Readable headings outside the scrolling, zoomable match viewport."""

    def __init__(self, parent: QGraphicsView) -> None:
        super().__init__(parent)
        self.setAccessibleName("Bracket headings")
        self.round_labels: list[QLabel] = []
        self._columns: tuple[tuple[str, QRectF], ...] = ()
        self.round_rows = 1

    def show_columns(
        self, columns: tuple[tuple[str, QRectF], ...], graphics: QGraphicsView
    ) -> None:
        if columns != self._columns:
            for label in self.round_labels:
                label.hide()
                label.deleteLater()
            self.round_labels.clear()
            self._columns = columns
            for text, _ in columns:
                label = QLabel(text, self)
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                label.setAccessibleName(text)
                self.round_labels.append(label)
        for index, (label, (text, column)) in enumerate(
            zip(self.round_labels, columns, strict=True)
        ):
            self._align_heading(
                label,
                (text, column),
                graphics,
                row=index % self.round_rows,
                span=self.round_rows,
            )

    def _align_heading(
        self,
        label: QLabel,
        heading: tuple[str, QRectF],
        graphics: QGraphicsView,
        *,
        row: int,
        span: int = 1,
    ) -> None:
        text, column = heading
        center = column.center()
        half_width = QPointF(column.width() * span / 2, 0)
        left = max(0, graphics.mapFromScene(center - half_width).x())
        right = min(self.width(), graphics.mapFromScene(center + half_width).x())
        width = max(0, min(right - left - 8, label.fontMetrics().horizontalAdvance(text) + 8))
        label.setVisible(
            width > 0
            and graphics.mapFromScene(column.topRight()).x() > 0
            and graphics.mapFromScene(column.topLeft()).x() < self.width()
        )
        label.setGeometry(
            max(left + 4, min(graphics.mapFromScene(center).x() - width // 2, right - width - 4)),
            self.height() // self.round_rows * row,
            width,
            self.height() // self.round_rows,
        )
        label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width))


class _BracketGraphics(QGraphicsView):
    def __init__(self, scene: QGraphicsScene) -> None:
        super().__init__(scene)
        self.columns: tuple[tuple[str, QRectF], ...] = ()
        self.heading = _BracketHeading(self)
        self.horizontalScrollBar().valueChanged.connect(self._refresh_headings)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if hasattr(self, "heading"):
            self._refresh_headings()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if hasattr(self, "heading") and event.type() == QEvent.Type.FontChange:
            self._refresh_headings()

    def _refresh_headings(self) -> None:
        self.heading.round_rows = self._round_rows()
        height = (
            self.heading.round_rows * (self.fontMetrics().lineSpacing() + 6) if self.columns else 0
        )
        if self.viewportMargins().top() != height:
            self.setViewportMargins(0, height, 0, 0)
        viewport = self.viewport().geometry()
        self.heading.setGeometry(viewport.left(), self.frameWidth(), viewport.width(), height)
        self.heading.setVisible(bool(self.columns))
        self.heading.show_columns(self.columns, self)

    def _round_rows(self) -> int:
        metrics = self.fontMetrics()
        for text, column in self.columns:
            width = column.width() * self.transform().m11()
            if metrics.horizontalAdvance(text) + 8 > width:
                return 2
        return 1


class _MatchCard(QGraphicsRectItem):
    def __init__(self, rectangle: QRectF, identifier: str, callback: Callable[[str], None]) -> None:
        super().__init__(rectangle)
        self._identifier = identifier
        self._callback = callback
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def trigger(self) -> None:
        self._callback(self._identifier)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.trigger()
        else:
            super().mousePressEvent(event)


class _ResultDialog(QDialog):
    def __init__(self, state: TournamentState, parent: QWidget, match_id: str = "") -> None:
        super().__init__(parent)
        active = [item for item in state.progress if item.status == "in_progress"]
        match = next((item for item in active if item.match_id == match_id), None)
        if not match_id and active:
            match = active[0]
        if match is None:
            raise ValueError("Choose a match in progress.")
        self._match_id = match.match_id
        self._winner: int | None = None
        self.setWindowTitle(
            f"Record Result · {_display_match_id(match.match_id)} · Table {match.table_number}"
        )
        self.setMinimumWidth(480)
        self.winner_buttons: list[QPushButton] = []
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Select the winner."))
        players = match_players(state, self._match_id)
        assert players[0] is not None and players[1] is not None
        duplicate = state.draw.names[players[0]] == state.draw.names[players[1]]
        for player, position in zip(players, ["Top player", "Bottom player"], strict=True):
            assert player is not None
            label = state.draw.names[player]
            if duplicate:
                label = f"{position}: {label}"
            button = self._player_button(label, player)
            self.winner_buttons.append(button)
            layout.addWidget(button)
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

    def _player_button(self, label: str, player: int) -> QPushButton:
        button = QPushButton()
        button.setText(
            QFontMetrics(button.font())
            .elidedText(label, Qt.TextElideMode.ElideRight, 520)
            .replace("&", "&&")
        )
        button.setAccessibleName(label)
        button.setMinimumHeight(48)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: self._choose_winner(player))
        for key in [Qt.Key.Key_Return, Qt.Key.Key_Enter]:
            shortcut = QShortcut(QKeySequence(key), button)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(button.click)
        return button

    def _choose_winner(self, player: int) -> None:
        self._winner = player
        self.accept()

    def selection(self) -> tuple[str, int]:
        if self._winner is None:
            raise ValueError("Choose a winner before recording a result.")
        return self._match_id, self._winner


class BracketView(QWidget):
    """Show match sources, automatic byes, and the conditional grand final."""

    back_requested = Signal()
    save_requested = Signal()
    result_requested = Signal(str, int)
    undo_requested = Signal()
    players_requested = Signal()
    resume_requested = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.draw: Draw | None = None
        self.tournament: TournamentState | None = None
        self.outcomes: dict[str, Outcome] = {}
        self.table_count = 1
        self.scheduling = False
        self.read_only = False
        self.match_rects: dict[str, QRectF] = {}
        self.held_cards: dict[str, _MatchCard] = {}
        self._hold_badge_items: list[QGraphicsTextItem] = []
        self._hold_yellow = True
        self._timer_items: list[tuple[QGraphicsTextItem, QRectF, MatchProgress]] = []
        self._start_clock()
        self.summary_label = TournamentSummary()
        self.status_label = QLabel()
        self.file_label = QLabel()
        self.file_label.setWordWrap(True)
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(32)
        self.scene = QGraphicsScene(self)
        self.scene.setBackgroundBrush(self.palette().brush(QPalette.ColorRole.Window))
        self.graphics = _BracketGraphics(self.scene)
        self.graphics.setAccessibleName("Tournament bracket")
        self.graphics.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.graphics.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.graphics.setMinimumSize(260, 200)
        self._build_actions()
        self._build_zoom_controls()
        self._build_layout()

    def _start_clock(self) -> None:
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._refresh_timers)
        self._clock.start(250)
        self._hold_blink = QTimer(self)
        self._hold_blink.timeout.connect(self._toggle_hold_color)

    def _build_zoom_controls(self) -> None:
        self._window_scale = 1.0
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(_MIN_ZOOM, _MAX_ZOOM)
        self.zoom_slider.setSingleStep(_ZOOM_STEP)
        self.zoom_slider.setPageStep(25)
        self.zoom_slider.setValue(_DEFAULT_ZOOM)
        self.zoom_slider.setAccessibleName("Bracket zoom")
        self.zoom_label = QLabel("&Zoom:")
        self.zoom_label.setBuddy(self.zoom_slider)
        self.zoom_percentage = QLabel("100%")
        self.zoom_percentage.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.zoom_slider.valueChanged.connect(self._update_zoom)

    def _title_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(self.title_label, 1)
        row.addWidget(self.zoom_label)
        row.addWidget(self.zoom_slider, 1)
        row.addWidget(self.zoom_percentage)
        return row

    def _build_actions(self) -> None:
        self.back_button = QPushButton("&Back to Setup")
        self.back_button.setMinimumHeight(40)
        self.back_button.setAutoDefault(False)
        self.back_button.clicked.connect(self.back_requested.emit)
        self.save_action = QAction("Save As…", self)
        self.save_action.setShortcut(QKeySequence(QKeySequence.StandardKey.SaveAs))
        self.save_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.save_action.triggered.connect(self.save_requested.emit)
        self.addAction(self.save_action)
        self.players_button = QPushButton("&Players…")
        self.players_button.setAutoDefault(False)
        self.players_button.setToolTip(
            "View players, put someone on hold, or withdraw an active participant."
        )
        self.players_button.clicked.connect(self.players_requested.emit)
        self.undo_button = QPushButton("&Undo Last Action")
        self.undo_button.setAutoDefault(False)
        self.undo_button.setEnabled(False)
        self.undo_button.setToolTip("No recorded actions to undo yet.")
        self.undo_button.clicked.connect(self.undo_requested.emit)

    def _build_layout(self) -> None:
        self._page_layout = QVBoxLayout(self)
        layout = self._page_layout
        self.title_label = QLabel("Bracket Preview")
        self.title_label.setWordWrap(True)
        self.hint_label = QLabel("Scroll to see all rounds. Return to setup to edit the draw.")
        self.hint_label.setWordWrap(True)
        layout.addLayout(self._title_row())
        layout.addWidget(self.summary_label)
        layout.addWidget(self.file_label)
        layout.addWidget(self.hint_label)
        layout.addWidget(self.status_label)
        layout.addWidget(self.graphics, 1)
        self.recap = BracketRecapView()
        self.recap.hide()
        layout.addWidget(self.recap, 1)
        self.recap_button = QPushButton("View &Bracket")
        self.recap_button.setAutoDefault(False)
        self.recap_button.hide()
        self.recap_button.clicked.connect(self._toggle_recap)
        actions = QHBoxLayout()
        actions.addWidget(self.undo_button)
        actions.addWidget(self.players_button)
        actions.addWidget(self.recap_button)
        actions.addWidget(self.back_button)
        layout.addLayout(actions)
        self._connect_keyboard()

    def _apply_scale(self, scale: float) -> None:
        font = QFont(self.font())
        font.setPointSizeF(PAGE_TITLE_POINT_SIZE * scale)
        font.setBold(True)
        self.title_label.setFont(font)
        margin = round(PAGE_MARGIN * scale)
        self._page_layout.setContentsMargins(margin, margin, margin, margin)
        self._page_layout.setSpacing(round(LAYOUT_SPACING * scale))
        self.status_label.setMinimumHeight(round(32 * scale))
        for button in [self.undo_button, self.players_button, self.recap_button, self.back_button]:
            button.setMinimumHeight(round(BUTTON_HEIGHT * scale))
        self.zoom_slider.setMinimumWidth(round(120 * scale))
        self.zoom_slider.setMaximumWidth(round(240 * scale))
        self.zoom_percentage.setMinimumWidth(QFontMetrics(self.font()).horizontalAdvance("200%"))
        self._window_scale = scale
        self._update_zoom(self.zoom_slider.value())

    def _update_zoom(self, value: int) -> None:
        percentage = round(value / _ZOOM_STEP) * _ZOOM_STEP
        if percentage != value:
            self.zoom_slider.setValue(percentage)
            return
        center = self.graphics.mapToScene(self.graphics.viewport().rect().center())
        scale = self._window_scale * percentage / _DEFAULT_ZOOM
        self.graphics.setTransform(QTransform.fromScale(scale, scale))
        self.graphics.centerOn(center)
        self.graphics._refresh_headings()
        self.zoom_percentage.setText(f"{percentage}%")

    def reset_zoom(self) -> None:
        """Restore the default bracket zoom without changing the tournament."""
        self.zoom_slider.setValue(_DEFAULT_ZOOM)

    def _connect_keyboard(self) -> None:
        for button in [self.undo_button, self.players_button, self.recap_button, self.back_button]:
            self._button_shortcuts(button)
        undo = QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), self)
        undo.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo.activated.connect(self.undo_button.click)
        self.setTabOrder(self.zoom_slider, self.graphics)
        self.setTabOrder(self.graphics, self.undo_button)
        self.setTabOrder(self.undo_button, self.players_button)
        self.setTabOrder(self.players_button, self.back_button)
        self.setTabOrder(self.back_button, self.zoom_slider)

    def _button_shortcuts(self, button: QPushButton) -> None:
        for key in [Qt.Key.Key_Return, Qt.Key.Key_Enter]:
            shortcut = QShortcut(QKeySequence(key), button)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(button.click)

    def show_draw(self, draw: Draw, table_count: int) -> None:
        """Replace the preview while preserving its immutable setup snapshot."""
        if table_count < 1:
            raise ValueError("At least one table is required.")
        if table_count > _MAX_TABLES:
            raise ValueError(f"At most {_MAX_TABLES} tables are supported.")
        self.reset_zoom()
        self.tournament = None
        self.outcomes = {}
        self._display_draw(draw, table_count)

    def show_tournament(self, state: TournamentState) -> None:
        """Restore the saved graph and show its results and occupied tables."""
        validate_tournament(state)
        self.tournament = state
        self.outcomes = resolved_outcomes(state)
        self._display_draw(state.draw, state.table_count)

    def _display_draw(self, draw: Draw, table_count: int) -> None:
        self.draw = draw
        self.table_count = table_count
        self.status_label.clear()
        locked = self.tournament is not None and self.tournament.draw_locked
        self.back_button.setText("&Back to Menu" if locked else "&Back to Setup")
        self.title_label.setText("Tournament Bracket" if locked else "Bracket Preview")
        self.hint_label.setText(
            "Tables are assigned automatically. Click an active match to report its winner."
            if locked
            else "Scroll to see all rounds. Return to setup to edit the draw."
        )
        self.summary_label.set_event(
            draw.tournament_format,
            len(draw.names),
            table_count,
            matches=self.tournament.progress if self.tournament is not None else None,
            finished=self.tournament is not None and tournament_finished(self.tournament),
        )
        self._timer_items.clear()
        self.held_cards.clear()
        self._hold_badge_items.clear()
        self.scene.clear()
        self.scene.setBackgroundBrush(self.palette().brush(QPalette.ColorRole.Window))
        self.match_rects.clear()
        winners = [match for match in draw.matches if match.section == "Winners"]
        bottom = self._place_section(winners, 20)
        if draw.tournament_format == "Double Elimination":
            losers = [match for match in draw.matches if match.section == "Losers"]
            self._place_section(losers, bottom + 40)
            self._place_finals(draw)
        self._draw_connectors(draw)
        self._set_column_headings(draw)
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-20, -20, 20, 20))
        self.graphics.horizontalScrollBar().setValue(0)
        self.graphics.verticalScrollBar().setValue(0)
        self.graphics._refresh_headings()
        self.set_scheduling(self.scheduling)
        self._sync_hold_blink()
        self._show_completion()
        self._show_recap()

    def _show_recap(self) -> None:
        finished = self.tournament is not None and tournament_finished(self.tournament)
        self.recap_button.setVisible(finished)
        self._set_recap_visible(finished)
        if finished and self.tournament is not None:
            self.recap.show_tournament(self.tournament)

    def _toggle_recap(self) -> None:
        self._set_recap_visible(self.recap.isHidden())

    def _set_recap_visible(self, visible: bool) -> None:
        self.recap.setVisible(visible)
        self.status_label.setVisible(not visible)
        self.graphics.setVisible(not visible)
        for widget in [self.zoom_label, self.zoom_slider, self.zoom_percentage, self.hint_label]:
            widget.setVisible(not visible)
        self.recap_button.setText("View &Bracket" if visible else "View &Recap")
        if visible:
            self.title_label.setText("Tournament")
        elif self.tournament is not None and self.tournament.draw_locked:
            self.title_label.setText("Tournament Bracket")

    def _show_completion(self) -> None:
        if self.tournament is None:
            return
        champion = champion_index(self.tournament)
        if champion is not None:
            self.status_label.setText(f"Winner: {self.tournament.draw.names[champion]}")
        elif tournament_finished(self.tournament):
            self.status_label.setText("Tournament finished · No winner")
        elif self.tournament.on_hold:
            active = any(item.status == "in_progress" for item in self.tournament.progress)
            count = len(self.tournament.on_hold)
            noun = "player" if count == 1 else "players"
            self.status_label.setText(
                f"{count} {noun} on hold · Use Players… to resume."
                if active
                else "All ready matches are waiting on players on hold. Use Players… to resume."
            )

    def set_scheduling(self, busy: bool) -> None:
        """Disable result entry while a scheduling snapshot is being computed."""
        self.scheduling = busy
        if busy:
            self.status_label.setText("Scheduling matches…")

    def _open_results(self, match_id: str = "") -> None:
        if self.scheduling or self.read_only or self.tournament is None:
            return
        if not any(
            item.match_id == match_id and item.status == "in_progress"
            for item in self.tournament.progress
        ):
            return
        dialog = _ResultDialog(self.tournament, self, match_id)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.result_requested.emit(*dialog.selection())

    def _request_resume(self, players: tuple[int, ...]) -> None:
        if self.scheduling or self.read_only or self.tournament is None or not players:
            return
        self.resume_requested.emit(players)

    def _sync_hold_blink(self) -> None:
        if self._hold_badge_items:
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
        color = QColor(_HOLD_YELLOW if self._hold_yellow else _HOLD_WHITE)
        for item in self._hold_badge_items:
            item.setDefaultTextColor(color)

    def _place_section(self, matches: list[PreviewMatch], top: float) -> float:
        if not matches:
            self._text("Loser of W1 advances to the grand final.", QPointF(20, top + 44))
            return top + 120
        rounds: dict[int, list[PreviewMatch]] = {}
        for match in matches:
            rounds.setdefault(match.round_number, []).append(match)
        height = max(len(group) for group in rounds.values()) * _ROW_STEP
        for round_number, group in rounds.items():
            x = 20 + (round_number - 1) * _COLUMN_STEP
            for index, match in enumerate(group):
                y = top + (index + 0.5) * height / len(group) - CARD_HEIGHT / 2
                self._card(match, QRectF(x, y, CARD_WIDTH, CARD_HEIGHT))
        return top + height

    def _place_finals(self, draw: Draw) -> None:
        columns = max(match.round_number for match in draw.matches if match.section != "Finals")
        x = 20 + columns * _COLUMN_STEP
        upper = [rect.center().y() for key, rect in self.match_rects.items() if key.startswith("W")]
        lower = [rect.center().y() for key, rect in self.match_rects.items() if key.startswith("L")]
        y = (sum(upper) / len(upper) + (sum(lower) / len(lower) if lower else max(upper) + 160)) / 2
        for match in draw.matches:
            if match.section == "Finals":
                self._card(match, QRectF(x, y - CARD_HEIGHT / 2, CARD_WIDTH, CARD_HEIGHT))
                x += _COLUMN_STEP

    def _set_column_headings(self, draw: Draw) -> None:
        """Build the complete header once per draw, independently of the viewport."""
        columns: dict[float, tuple[str, QRectF]] = {}
        for match in draw.matches:
            rectangle = self.match_rects[match.identifier]
            section = "Final" if match.section == "Finals" else "Round"
            label = f"{section} {match.round_number}"
            column = QRectF(rectangle)
            column.setWidth(_COLUMN_STEP)
            column.moveCenter(rectangle.center())
            columns.setdefault(column.center().x(), (label, column))
        self.graphics.columns = tuple(columns[key] for key in sorted(columns))

    def _text(
        self,
        text: str,
        position: QPointF,
        *,
        bold: bool = False,
        color_role: QPalette.ColorRole = QPalette.ColorRole.WindowText,
    ) -> QGraphicsTextItem:
        font = QFont(self.font())
        font.setPointSize(BODY_POINT_SIZE)
        font.setBold(bold)
        item = self.scene.addText(text, font)
        item.setDefaultTextColor(self.palette().color(color_role))
        item.setPos(position)
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        return item

    def _slot_label(self, source: Source) -> str:
        assert self.draw is not None
        if source.player_index is not None:
            return self._player_label(source.player_index)
        if source.match_id is not None:
            if source.match_id in self.outcomes:
                player_index = self.outcomes[source.match_id][int(source.loser)]
                return self._player_label(player_index) if player_index is not None else "Bye"
            outcome = "Loser" if source.loser else "Winner"
            return f"{outcome} of {_display_match_id(source.match_id)}"
        return "Bye"

    def _player_label(self, player_index: int) -> str:
        assert self.draw is not None
        name = self.draw.names[player_index]
        if self.tournament is not None and player_index in self.tournament.withdrawn:
            return f"{name} · Withdrawn"
        if self.tournament is not None and player_index in self.tournament.on_hold:
            return f"{name} · On hold"
        return name

    def _card(self, match: PreviewMatch, rectangle: QRectF) -> None:
        self.match_rects[match.identifier] = rectangle
        pen = QPen(Qt.GlobalColor.white)
        pen.setWidthF(_LINE_WIDTH)
        progress = (
            next(
                (item for item in self.tournament.progress if item.match_id == match.identifier),
                None,
            )
            if self.tournament is not None
            else None
        )
        held_players = self._held_match_players(match)
        card = self._build_card_frame(match, progress, rectangle, held_players)
        card.setPen(pen)
        card.setBrush(self.palette().brush(QPalette.ColorRole.Base))
        self.scene.addItem(card)
        origin = rectangle.topLeft()
        self._card_text(_display_match_id(match.identifier), origin + QPointF(12, 8), bold=True)
        self._table_badge(progress, rectangle, held=bool(held_players))
        winner = progress.winner_index if progress is not None else None
        for source, offset in zip(match.slots, [44, 80], strict=True):
            won = winner is not None and _resolve(source, self.outcomes) == winner
            label = self._card_text(
                self._slot_label(source),
                origin + QPointF(12, offset),
                bold=won,
                center_x=rectangle.center().x(),
            )
            if won:
                label.setDefaultTextColor(QColor(_winner_green(card.brush().color())))
        hold_start = self._held_match_start_ms(held_players)
        if note := self._match_note(match, progress):
            timed = (progress is not None and progress.started_at_ms is not None) or (
                hold_start is not None
            )
            self._card_note(note, origin + QPointF(12, 116), timed=timed)
        if hold_start is not None:
            self._timer_badge(MatchProgress(match.identifier, started_at_ms=hold_start), rectangle)
        else:
            self._timer_badge(progress, rectangle)

    def _build_card_frame(
        self,
        match: PreviewMatch,
        progress: MatchProgress | None,
        rectangle: QRectF,
        held_players: tuple[int, ...],
    ) -> QGraphicsRectItem:
        if progress is not None and progress.status == "in_progress":
            return _MatchCard(rectangle, match.identifier, self._open_results)
        if held_players and self.tournament is not None:

            def resume_match(_: str) -> None:
                self._request_resume(held_players)

            card = _MatchCard(rectangle, match.identifier, resume_match)
            if self.read_only or self.scheduling:
                card.setCursor(Qt.CursorShape.ArrowCursor)
            self.held_cards[match.identifier] = card
            return card
        return QGraphicsRectItem(rectangle)

    def _held_match_start_ms(self, held_players: tuple[int, ...]) -> int | None:
        if self.tournament is None or not held_players:
            return None
        starts = [
            value
            for player in held_players
            if (value := hold_start_ms(self.tournament, player)) is not None
        ]
        return min(starts) if starts else None

    def _timer_badge(self, progress: MatchProgress | None, rectangle: QRectF) -> None:
        if progress is None or progress.started_at_ms is None:
            return
        item = self._text("", rectangle.bottomRight(), color_role=QPalette.ColorRole.Text)
        self._timer_items.append((item, rectangle, progress))
        self._refresh_timers()

    def _refresh_timers(self) -> None:
        self.summary_label.refresh()
        for item, rectangle, progress in self._timer_items:
            item.setPlainText(_timer_text(progress.started_at_ms, progress.finished_at_ms))
            item.setScale(min(1.0, _TIMER_WIDTH / item.boundingRect().width()))
            item.setPos(
                rectangle.right() - 12 - item.sceneBoundingRect().width(),
                rectangle.bottom() - 8 - item.sceneBoundingRect().height(),
            )

    def _table_badge(
        self, progress: MatchProgress | None, rectangle: QRectF, *, held: bool = False
    ) -> None:
        if self.tournament is None:
            return
        if progress is not None and progress.status == "in_progress":
            assert progress.table_number is not None
            text = f"Table {progress.table_number}"
            color = QColor(_winner_green(self.palette().color(QPalette.ColorRole.Base)))
        elif held:
            text = "Waiting"
            color = QColor(_HOLD_YELLOW)
        else:
            return
        item = self._text(text, rectangle.topLeft() + QPointF(12, 8), bold=True)
        item.setScale(min(1.0, (CARD_WIDTH - 112) / item.boundingRect().width()))
        item.setX(rectangle.right() - 12 - item.sceneBoundingRect().width())
        item.setDefaultTextColor(color)
        if held:
            self._hold_badge_items.append(item)

    def _card_note(self, text: str, position: QPointF, *, timed: bool) -> None:
        width = CARD_WIDTH - 32 - (_TIMER_WIDTH if timed else 0)
        item = self._text(text, position, color_role=QPalette.ColorRole.Text)
        metrics = QFontMetrics(item.font())
        item.setPlainText(metrics.elidedText(text, Qt.TextElideMode.ElideRight, 2 * width))
        item.setTextWidth(width)
        item.setScale(min(1.0, 40 / item.boundingRect().height()))

    def _card_text(
        self,
        text: str,
        position: QPointF,
        *,
        bold: bool = False,
        center_x: float | None = None,
    ) -> QGraphicsTextItem:
        item = self._text(text, position, bold=bold, color_role=QPalette.ColorRole.Text)
        item.setPlainText(
            QFontMetrics(item.font()).elidedText(text, Qt.TextElideMode.ElideRight, CARD_WIDTH - 32)
        )
        if center_x is not None:
            item.setPos(center_x - item.boundingRect().width() / 2, position.y())
        return item

    def _held_match_players(self, match: PreviewMatch) -> tuple[int, ...]:
        if (
            self.tournament is None
            or not self.tournament.on_hold
            or match.identifier in self.outcomes
        ):
            return ()
        players = tuple(_resolve(source, self.outcomes) for source in match.slots)
        if any(player is None for player in players):
            return ()
        return tuple(
            player for player in players if player is not None and player in self.tournament.on_hold
        )

    def _match_note(self, match: PreviewMatch, progress: MatchProgress | None) -> str:
        if self.tournament is None or progress is None or progress.status == "pending":
            return "On hold" if self._held_match_players(match) else self._preview_note(match)
        if progress.status == "forfeit":
            return "Forfeit"
        if progress.status == "no_contest":
            return "No contest · No eligible participants"
        if progress.status == "in_progress":
            assert progress.table_number is not None
            labels = {table.number: table.label for table in self.tournament.table_labels}
            table_label = labels.get(progress.table_number, f"Table {progress.table_number}")
            return f"In progress · {table_label}"
        return ""

    def _preview_note(self, match: PreviewMatch) -> str:
        if match.conditional:
            if "GF" in self.outcomes and self.tournament is not None:
                final = next(
                    item for item in self.tournament.draw.matches if item.identifier == "GF"
                )
                upper = final.slots[0]
                upper_player = (
                    self.outcomes[upper.match_id][int(upper.loser)]
                    if upper.match_id is not None
                    else upper.player_index
                )
                if self.outcomes["GF"][0] == upper_player:
                    return "Not needed"
            return "If losers' finalist wins F1"
        if all(source.empty for source in match.slots):
            return "Unused slot"
        return ""

    def _draw_connectors(self, draw: Draw) -> None:
        matches = {match.identifier: match for match in draw.matches}
        for match in draw.matches:
            if match.identifier == "RESET":
                # Both F2 slots come from F1, so connect the cards once.
                self._connector(
                    self.match_rects["GF"], self.match_rects["RESET"], None, loser=False
                )
                continue
            for index, source in enumerate(match.slots):
                if source.match_id is None:
                    continue
                earlier = matches[source.match_id]
                if match.section in {"Finals", earlier.section}:
                    self._connector(
                        self.match_rects[source.match_id],
                        self.match_rects[match.identifier],
                        index,
                        loser=source.loser,
                    )

    def _connector(self, source: QRectF, target: QRectF, slot: int | None, *, loser: bool) -> None:
        start = QPointF(source.right(), source.center().y())
        path = QPainterPath(start)
        if slot is None:
            path.lineTo(target.left(), target.center().y())
        else:
            end = QPointF(target.left(), target.top() + 60 + slot * 36)
            middle_x = end.x() - 30
            path.lineTo(middle_x, start.y())
            path.lineTo(middle_x, end.y())
            path.lineTo(end)
        pen = QPen(Qt.GlobalColor.white)
        pen.setWidthF(_LINE_WIDTH)
        if loser:
            pen.setStyle(Qt.PenStyle.DashLine)
        self.scene.addPath(path, pen).setZValue(-1)
