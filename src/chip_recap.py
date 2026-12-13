"""Scrollable post-tournament recap for chip events."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QLabel,
    QScrollArea,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from chip_stats import ChipRecap, build_recap, duration_ms
from chip_tournament import ChipTournament, champion_index
from recap_podium import RecapContent, podium_places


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

    @staticmethod
    def _table(headers: list[str], layout: QVBoxLayout, rows: int) -> QTreeWidget:
        table = QTreeWidget()
        table.setHeaderLabels(headers)
        table.setRootIsDecorated(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAccessibleName(headers[0] + " results")
        table.header().setStretchLastSection(False)
        table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        stretch_column = 1 if headers[0] == "Match" else 0
        table.header().setSectionResizeMode(stretch_column, QHeaderView.ResizeMode.Stretch)
        table.setMinimumHeight(60)
        table.setToolTip(f"{rows} results")
        layout.addWidget(table, 1)
        return table

    def _players(self, state: ChipTournament, recap: ChipRecap, layout: QVBoxLayout) -> None:
        layout.addWidget(_text("Player records", heading=True))
        table = self._table(
            ["Player", "Played", "Wins", "Losses", "Win %", "Best streak", "Chips", "Status"],
            layout,
            len(state.players),
        )
        for index, player in enumerate(state.players):
            wins, losses = recap.wins[index], recap.losses[index]
            played = wins + losses
            percent = wins / played * 100 if played else 0.0
            status = (
                "Winner"
                if index == champion_index(state)
                else "Withdrawn"
                if player.withdrawn_round is not None
                else "Eliminated"
            )
            item = _RecordItem(
                [
                    player.name,
                    str(played),
                    str(wins),
                    str(losses),
                    f"{percent:.1f}%" if played else "—",
                    str(recap.streaks[index]),
                    f"{player.starting_chips} → {player.chips}",
                    status,
                ]
            )
            for column, value in enumerate(
                [played, wins, losses, percent, recap.streaks[index]], 1
            ):
                item.setData(column, Qt.ItemDataRole.UserRole, value)
            table.addTopLevelItem(item)
        table.setSortingEnabled(True)
        table.sortItems(2, Qt.SortOrder.DescendingOrder)

    def _matches(self, state: ChipTournament, layout: QVBoxLayout) -> None:
        layout.addWidget(_text("Full match history", heading=True))
        matches = [match for round_ in state.rounds for match in round_.matches]
        table = self._table(
            ["Match", "Players", "Winner", "Outcome", "Duration"], layout, len(matches)
        )
        for match in matches:
            winner = (
                state.players[match.winner_index].name if match.winner_index is not None else "—"
            )
            table.addTopLevelItem(
                QTreeWidgetItem(
                    [
                        match.identifier,
                        " vs ".join(state.players[index].name for index in match.players),
                        winner,
                        match.disposition.capitalize(),
                        _duration(duration_ms(match)),
                    ]
                )
            )
