"""Derived chip tournament statistics; saved results remain the source of truth."""

from dataclasses import dataclass
from statistics import median

from chip_tournament import ChipMatch, ChipTournament, champion_index


def duration_ms(match: ChipMatch) -> int | None:
    if (
        match.disposition != "played"
        or match.winner_index is None
        or match.started_at_ms is None
        or match.finished_at_ms is None
    ):
        return None
    return match.finished_at_ms - match.started_at_ms


@dataclass(frozen=True)
class ChipRecap:
    wins: tuple[int, ...]
    losses: tuple[int, ...]
    streaks: tuple[int, ...]
    played: int
    forfeits: int
    cancelled: int
    path: tuple[ChipMatch, ...]
    median_ms: float | None
    shortest: tuple[ChipMatch, ...]
    longest: tuple[ChipMatch, ...]
    timed: int


def _records(state: ChipTournament) -> tuple[tuple[int, ...], ...]:
    wins, losses, streaks, current = ([0] * len(state.players) for _ in range(4))
    for round_ in state.rounds:
        for match in round_.matches:
            if match.disposition != "played" or match.winner_index is None:
                continue
            winner = match.winner_index
            loser = next(index for index in match.players if index != winner)
            wins[winner] += 1
            losses[loser] += 1
            current[winner] += 1
            current[loser] = 0
            streaks[winner] = max(streaks[winner], current[winner])
    return tuple(map(tuple, (wins, losses, streaks)))


def build_recap(state: ChipTournament) -> ChipRecap:
    """Summarize played matches, keeping automatic outcomes separate."""
    matches = tuple(match for round_ in state.rounds for match in round_.matches)
    wins, losses, streaks = _records(state)
    timings = {match.identifier: duration_ms(match) for match in matches}
    durations = [value for value in timings.values() if value is not None]
    champion = champion_index(state)
    return ChipRecap(
        wins=wins,
        losses=losses,
        streaks=streaks,
        played=sum(wins),
        forfeits=sum(match.disposition == "forfeit" for match in matches),
        cancelled=sum(match.disposition == "cancelled" for match in matches),
        path=tuple(match for match in matches if champion in match.players)
        if champion is not None
        else (),
        median_ms=median(durations) if durations else None,
        shortest=tuple(
            match for match in matches if durations and timings[match.identifier] == min(durations)
        ),
        longest=tuple(
            match for match in matches if durations and timings[match.identifier] == max(durations)
        ),
        timed=len(durations),
    )
