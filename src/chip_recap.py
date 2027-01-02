"""Scrollable post-tournament recap for chip events."""

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QMoveEvent, QPainter, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QLabel,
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

from chip_stats import ChipRecap, build_recap, duration_ms
from chip_tournament import ChipTournament
from recap_podium import RecapContent, podium_places
from theme import THEME
from ui_widgets import SurfacePanel


def _duration(value: float | None) -> str:
    if value is None:
        return "Unavailable"
    seconds = int(value / 1000)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes}:{seconds:02d}"


def _text(value: str, *, heading: bool = False) -> QLabel:
    label = QLabel(value)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    if heading:
        font = label.font()
        font.setBold(True)
        label.setFont(font)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


_LIGHT_BACKGROUND_THRESHOLD = 128


def _winner_green(background: QColor) -> str:
    return "#15803d" if background.lightness() >= _LIGHT_BACKGROUND_THRESHOLD else "#4ade80"


class _PlayersDelegate(QStyledItemDelegate):
    """Draw both names in the Players cell, keeping each visible on narrow screens."""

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
            QStyle.ControlElement.CE_ItemViewItem, item, painter, option.widget
        )
        names, winner = index.data(Qt.ItemDataRole.UserRole)
        painter.save()
        self._draw_players(painter, item, names, winner)
        painter.restore()

    @staticmethod
    def _draw_players(
        painter: QPainter, item: QStyleOptionViewItem, names: list[str], winner: int | None
    ) -> None:
        selected = item.state & QStyle.StateFlag.State_Selected
        background = item.palette.highlight() if selected else item.palette.base()
        text = item.palette.highlightedText() if selected else item.palette.text()
        green = QColor(_winner_green(background.color()))
        rect = item.rect.adjusted(3, 0, -3, 0)
        separator = " vs "
        bold = QFont(item.font)
        bold.setBold(True)
        for position, name in enumerate(names):
            has_opponent = position == 0 and len(names) > 1
            painter.setFont(bold if position == winner else item.font)
            painter.setPen(green if position == winner else text.color())
            width = rect.width()
            if has_opponent:
                # Reserve up to half the space for the opponent, lending unused space back.
                width -= item.fontMetrics.horizontalAdvance(separator)
                opponent = QFontMetrics(bold if winner == 1 else item.font)
                width -= min(width // 2, opponent.horizontalAdvance(names[1]))
            metrics = painter.fontMetrics()
            label = metrics.elidedText(name, Qt.TextElideMode.ElideRight, width)
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter, label)
            if has_opponent:
                rect.setLeft(rect.left() + metrics.horizontalAdvance(label))
                painter.setFont(item.font)
                painter.setPen(text.color())
                painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter, separator)
                rect.setLeft(rect.left() + item.fontMetrics.horizontalAdvance(separator))


def _history_item(
    identifier: str,
    participants: list[tuple[int, str]],
    winner_index: int | None,
    duration: int | None,
) -> QTreeWidgetItem:
    names = [name for _, name in participants]
    players = " vs ".join(names)
    item = QTreeWidgetItem([identifier, players, _duration(duration)])
    item.setForeground(0, QColor(THEME.text_dim))
    item.setForeground(2, QColor(THEME.text_muted))
    item.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    winner = next((i for i, (index, _) in enumerate(participants) if index == winner_index), None)
    item.setData(1, Qt.ItemDataRole.UserRole, (names, winner))
    description = players if winner is None else f"{players}, winner: {names[winner]}"
    item.setData(1, Qt.ItemDataRole.AccessibleTextRole, description)
    return item


class _RecordItem(QTreeWidgetItem):
    def __lt__(self, other: QTreeWidgetItem) -> bool:
        tree = self.treeWidget()
        column = tree.sortColumn() if tree is not None else 0
        left = self.data(column, Qt.ItemDataRole.UserRole)
        right = other.data(column, Qt.ItemDataRole.UserRole)
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            return bool(left < right)
        return self.text(column).casefold() < other.text(column).casefold()


_SIDE_BY_SIDE_WIDTH = 1400


class _RecapTables(QSplitter):
    """Share the available height, stacking the tables in smaller windows."""

    def __init__(self) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self.setAccessibleName("Player records and full match history")
        self.setChildrenCollapsible(False)
        self.setMinimumHeight(0)
        self.player_layout = self._pane()
        self.match_layout = self._pane()
        self.setStretchFactor(0, 1)
        self.setStretchFactor(1, 1)

    def _pane(self) -> QVBoxLayout:
        pane = QWidget()
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.addWidget(pane)
        return layout

    def resizeEvent(self, event: QResizeEvent) -> None:
        orientation = (
            Qt.Orientation.Horizontal
            if event.size().width() >= _SIDE_BY_SIDE_WIDTH
            else Qt.Orientation.Vertical
        )
        if self.orientation() != orientation:
            self.setOrientation(orientation)
            self.setSizes([1, 1])
        super().resizeEvent(event)


class ChipRecapView(QScrollArea):
    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("Completed chip tournament recap")

    def show_tournament(self, state: ChipTournament) -> None:
        recap = build_recap(state)
        tables = _RecapTables()
        self._players(state, recap, tables.player_layout)
        self._matches(state, tables.match_layout)
        content = RecapContent(podium_places(state), tables)
        previous = self.takeWidget()
        if previous is not None:
            previous.deleteLater()
        self.setWidget(content)
        self.verticalScrollBar().setValue(0)

    def moveEvent(self, event: QMoveEvent) -> None:
        super().moveEvent(event)
        if isinstance(content := self.widget(), RecapContent):
            content._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if isinstance(content := self.widget(), RecapContent):
            content._fit()

    @staticmethod
    def _table(title: str, headers: list[str], layout: QVBoxLayout) -> QTreeWidget:
        panel = SurfacePanel(title)
        table = QTreeWidget()
        table.setObjectName("surfaceTree")
        table.setHeaderLabels(headers)
        table.setRootIsDecorated(False)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAccessibleName(headers[0] + " results")
        table.header().setStretchLastSection(False)
        table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        stretch_column = 1 if headers[0] == "Match" else 0
        table.header().setSectionResizeMode(stretch_column, QHeaderView.ResizeMode.Stretch)
        table.setMinimumHeight(60)
        panel.body_layout.addWidget(table, 1)
        layout.addWidget(panel, 1)
        return table

    @staticmethod
    def _player_table(layout: QVBoxLayout) -> QTreeWidget:
        return ChipRecapView._table(
            "Player records",
            ["Player", "Played", "Wins", "Losses", "Win %", "Best streak"],
            layout,
        )

    @staticmethod
    def _history_table(layout: QVBoxLayout) -> QTreeWidget:
        table = ChipRecapView._table("Full match history", ["Match", "Players", "Duration"], layout)
        table.setItemDelegateForColumn(1, _PlayersDelegate(table))
        return table

    def _players(self, state: ChipTournament, recap: ChipRecap, layout: QVBoxLayout) -> None:
        table = self._player_table(layout)
        for index, player in enumerate(state.players):
            wins, losses = recap.wins[index], recap.losses[index]
            played = wins + losses
            percent = wins / played * 100 if played else 0.0
            item = _RecordItem(
                [
                    player.name,
                    str(played),
                    str(wins),
                    str(losses),
                    f"{percent:.1f}%" if played else "—",
                    str(recap.streaks[index]),
                ]
            )
            for column, value in enumerate(
                [played, wins, losses, percent, recap.streaks[index]], 1
            ):
                item.setData(column, Qt.ItemDataRole.UserRole, value)
                item.setTextAlignment(
                    column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            table.addTopLevelItem(item)
        table.setSortingEnabled(True)
        table.sortItems(2, Qt.SortOrder.DescendingOrder)

    def _matches(self, state: ChipTournament, layout: QVBoxLayout) -> None:
        matches = [match for round_ in state.rounds for match in round_.matches]
        table = self._history_table(layout)
        for match in matches:
            participants = [(index, state.players[index].name) for index in match.players]
            table.addTopLevelItem(
                _history_item(
                    match.identifier, participants, match.winner_index, duration_ms(match)
                )
            )
