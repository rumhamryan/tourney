"""Post-event results derived from single and double elimination brackets."""

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QTreeWidgetItem, QVBoxLayout

from chip_recap import ChipRecapView, _duration, _RecapTables, _RecordItem, _text
from recap_podium import RecapContent, _bracket_groups, podium_places
from tournament_state import (
    TournamentState,
    champion_index,
    match_players,
    resolved_outcomes,
)

_WINS_COLUMN = 2


@dataclass(frozen=True)
class BracketResult:
    identifier: str
    round_number: int
    players: tuple[int | None, int | None]
    winner: int | None
    status: str
    duration: int | None


def _results(state: TournamentState) -> tuple[BracketResult, ...]:
    outcomes = resolved_outcomes(state)
    progress = {item.match_id: item for item in state.progress}
    results = []
    for match in state.draw.matches:
        if match.identifier not in outcomes:
            continue
        item = progress.get(match.identifier)
        players = match_players(state, match.identifier)
        if not any(index is not None for index in players):
            continue
        status = item.status if item is not None else "bye"
        duration = None
        if (
            item is not None
            and status == "completed"
            and item.started_at_ms is not None
            and item.finished_at_ms is not None
        ):
            duration = item.finished_at_ms - item.started_at_ms
        results.append(
            BracketResult(
                match.identifier,
                match.round_number,
                players,
                outcomes[match.identifier][0],
                status,
                duration,
            )
        )
    return tuple(results)


@dataclass(frozen=True)
class BracketRecap:
    matches: tuple[BracketResult, ...]
    wins: tuple[int, ...]
    losses: tuple[int, ...]
    streaks: tuple[int, ...]


def build_recap(state: TournamentState) -> BracketRecap:
    """Count played results separately from byes and administrative outcomes."""
    matches = _results(state)
    wins, losses, streaks, current = ([0] * len(state.draw.names) for _ in range(4))
    for match in matches:
        if match.status != "completed" or match.winner is None:
            continue
        winner = match.winner
        loser = next(index for index in match.players if index != winner)
        assert loser is not None
        wins[winner] += 1
        losses[loser] += 1
        current[winner] += 1
        current[loser] = 0
        streaks[winner] = max(streaks[winner], current[winner])
    return BracketRecap(matches, tuple(wins), tuple(losses), tuple(streaks))


def _advancement(state: TournamentState) -> tuple[int, ...]:
    scores = [0] * len(state.draw.names)
    for priority, players in _bracket_groups(state).items():
        for player in players:
            scores[player] = priority
    winner = champion_index(state)
    if winner is not None:
        scores[winner] = max(scores) + 1
    return tuple(scores)


class _BracketRecordItem(_RecordItem):
    def __init__(self, values: list[str], advancement: int) -> None:
        super().__init__(values)
        self._wins = int(values[_WINS_COLUMN])
        self._advancement = advancement

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        tree = self.treeWidget()
        if (
            tree is not None
            and tree.sortColumn() == _WINS_COLUMN
            and isinstance(other, _BracketRecordItem)
        ):
            return (self._wins, self._advancement) < (other._wins, other._advancement)
        return super().__lt__(other)


class BracketRecapView(QScrollArea):
    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("Completed elimination tournament recap")

    def show_tournament(self, state: TournamentState) -> None:
        self.setAccessibleName(f"Completed {state.draw.tournament_format.lower()} tournament recap")
        recap = build_recap(state)
        tables = _RecapTables()
        self._players(state, recap, tables.player_layout)
        self._matches(state, recap, tables.match_layout)
        content = RecapContent(podium_places(state), tables)
        previous = self.takeWidget()
        if previous is not None:
            previous.deleteLater()
        self.setWidget(content)
        self.verticalScrollBar().setValue(0)

    @staticmethod
    def _players(state: TournamentState, recap: BracketRecap, layout: QVBoxLayout) -> None:
        advancement = _advancement(state)
        layout.addWidget(_text("Player records", heading=True))
        table = ChipRecapView._table(
            ["Player", "Played", "Wins", "Losses", "Win %", "Best streak", "Status"],
            layout,
            len(state.draw.names),
        )
        for index, name in enumerate(state.draw.names):
            wins, losses = recap.wins[index], recap.losses[index]
            played = wins + losses
            percent = wins / played * 100 if played else 0.0
            status = (
                "Winner"
                if index == champion_index(state)
                else "Withdrawn"
                if index in state.withdrawn
                else "Eliminated"
            )
            item = _BracketRecordItem(
                [
                    name,
                    str(played),
                    str(wins),
                    str(losses),
                    f"{percent:.1f}%" if played else "—",
                    str(recap.streaks[index]),
                    status,
                ],
                advancement[index],
            )
            for column, value in enumerate(
                [played, wins, losses, percent, recap.streaks[index]], 1
            ):
                item.setData(column, Qt.ItemDataRole.UserRole, value)
            table.addTopLevelItem(item)
        table.setSortingEnabled(True)
        table.sortItems(_WINS_COLUMN, Qt.SortOrder.DescendingOrder)

    def _matches(self, state: TournamentState, recap: BracketRecap, layout: QVBoxLayout) -> None:
        layout.addWidget(_text("Full match history", heading=True))
        table = ChipRecapView._table(
            ["Match", "Players", "Winner", "Outcome", "Duration"],
            layout,
            len(recap.matches),
        )
        for match in recap.matches:
            table.addTopLevelItem(
                QTreeWidgetItem(
                    [
                        match.identifier,
                        " vs ".join(
                            state.draw.names[index] for index in match.players if index is not None
                        ),
                        state.draw.names[match.winner] if match.winner is not None else "—",
                        match.status.replace("_", " ").title(),
                        _duration(match.duration),
                    ]
                )
            )
