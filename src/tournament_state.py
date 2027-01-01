"""Complete, immutable tournament snapshots independent of the desktop UI."""

from collections import Counter
from dataclasses import dataclass, field, replace
from time import time_ns

from bracket_preview import Draw, PreviewMatch, Source, build_preview

_MAX_TABLES = 30
_MIN_PLAYERS = 2
_MAX_PLAYERS = 64
Outcome = tuple[int | None, int | None]


@dataclass(frozen=True)
class MatchProgress:
    """Progress for a numbered match; omitted matches are pending.

    Player indices refer to draw order, keeping duplicate names distinct.
    Only in-progress matches occupy tables; completed matches retain a winner.
    """

    match_id: str
    status: str = "pending"
    winner_index: int | None = None
    table_number: int | None = None
    # Timing metadata does not affect replayed results or scheduling identity.
    started_at_ms: int | None = field(default=None, compare=False)
    finished_at_ms: int | None = field(default=None, compare=False)


def _validate_timing(start: int | None, finish: int | None) -> None:
    if any(
        value is not None and (type(value) is not int or value < 0) for value in (start, finish)
    ):
        raise ValueError("Match timestamps must be nonnegative whole milliseconds.")
    if finish is not None and (start is None or finish < start):
        raise ValueError("A match cannot finish before it starts.")


def _timer_text(start: int | None, finish: int | None, *, hours: bool = False) -> str:
    if start is None:
        return "00:00:00" if hours else "00:00"
    end = time_ns() // 1_000_000 if finish is None else finish
    seconds = max(0, end - start) // 1000
    minutes, seconds = divmod(seconds, 60)
    if hours:
        elapsed_hours, minutes = divmod(minutes, 60)
        return f"{elapsed_hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


@dataclass(frozen=True)
class TableLabel:
    """An optional label override for a one-based table number."""

    number: int
    label: str


@dataclass(frozen=True)
class TournamentState:
    """Everything needed to restore the same draw and its progress.

    Entry order is saved separately from randomized draw order. A locked
    draw stays locked even after all results have been undone. Table labels
    default to 'Table N', so large table counts need no list allocation.
    """

    draw: Draw
    entry_names: tuple[str, ...]
    table_count: int
    progress: tuple[MatchProgress, ...] = ()
    table_labels: tuple[TableLabel, ...] = ()
    draw_locked: bool = False
    withdrawn: tuple[int, ...] = ()
    on_hold: tuple[int, ...] = ()
    # Timing metadata does not affect replayed results or scheduling identity.
    hold_started_at_ms: tuple[int | None, ...] = field(default=(), compare=False)


def _valid_number(value: int | None, maximum: int) -> bool:
    return type(value) is int and 1 <= value <= maximum


def _validate_names(names: tuple[str, ...]) -> None:
    if not _MIN_PLAYERS <= len(names) <= _MAX_PLAYERS or any(
        not isinstance(name, str) or not name.strip() or name != name.strip() for name in names
    ):
        raise ValueError(f"Players must contain {_MIN_PLAYERS}–{_MAX_PLAYERS} nonblank names.")


def _validate_draw(draw: Draw) -> None:
    _validate_names(draw.names)
    for match in draw.matches:
        if type(match.round_number) is not int or type(match.conditional) is not bool:
            raise ValueError("Invalid match round or conditional flag.")
        for source in match.slots:
            if type(source.loser) is not bool or (
                source.player_index is not None and type(source.player_index) is not int
            ):
                raise ValueError("Invalid match source.")
    if draw != build_preview(draw.names, draw.tournament_format):
        raise ValueError("The saved bracket structure is invalid for this format and player count.")


def _validate_tables(state: TournamentState) -> None:
    if not _valid_number(state.table_count, _MAX_TABLES):
        raise ValueError(f"The table count must be a positive whole number up to {_MAX_TABLES}.")
    seen: set[int] = set()
    for table in state.table_labels:
        if not _valid_number(table.number, state.table_count) or table.number in seen:
            raise ValueError("Table labels must reference distinct, existing tables.")
        if not isinstance(table.label, str) or not table.label.strip():
            raise ValueError("Table labels cannot be blank.")
        seen.add(table.number)


def _progress_by_id(state: TournamentState) -> dict[str, MatchProgress]:
    identifiers = {match.identifier for match in state.draw.matches}
    progress: dict[str, MatchProgress] = {}
    for item in state.progress:
        if item.match_id not in identifiers or item.match_id in progress:
            raise ValueError("Match progress must reference distinct, existing matches.")
        if item.status not in {"pending", "in_progress", "completed", "forfeit", "no_contest"}:
            raise ValueError("Unknown match status.")
        if item.status != "pending" and not state.draw_locked:
            raise ValueError("The draw must be locked once a match starts.")
        if item.status == "pending" and (
            item.winner_index is not None or item.table_number is not None
        ):
            raise ValueError("Pending matches cannot have a result or occupy a table.")
        _validate_timing(item.started_at_ms, item.finished_at_ms)
        if item.status == "in_progress" and item.finished_at_ms is not None:
            raise ValueError("An active match cannot have a finish timestamp.")
        progress[item.match_id] = item
    return progress


def _resolve(source: Source, outcomes: dict[str, Outcome]) -> int | None:
    if source.match_id is None:
        return source.player_index
    outcome = outcomes.get(source.match_id)
    return outcome[int(source.loser)] if outcome is not None else None


def _ready(match: PreviewMatch, outcomes: dict[str, Outcome], draw: Draw) -> bool:
    if any(
        source.match_id is not None and source.match_id not in outcomes for source in match.slots
    ):
        return False
    if match.conditional:
        final = next(item for item in draw.matches if item.identifier == "GF")
        return outcomes.get("GF", (None, None))[0] == _resolve(final.slots[1], outcomes)
    return True


def _validate_active(
    item: MatchProgress, present: list[int], state: TournamentState, occupied: set[int]
) -> None:
    if any(player in state.withdrawn for player in present):
        raise ValueError("Withdrawn players cannot occupy a table.")
    if any(player in state.on_hold for player in present):
        raise ValueError("Players on hold cannot occupy a table.")
    if (
        not _valid_number(item.table_number, state.table_count)
        or item.table_number in occupied
        or item.winner_index is not None
    ):
        raise ValueError("An active match needs an available table and cannot have a winner.")
    assert item.table_number is not None
    occupied.add(item.table_number)


def resolved_outcomes(state: TournamentState) -> dict[str, Outcome]:
    """Resolve completed matches and byes, rejecting inconsistent progress."""
    progress = _progress_by_id(state)
    outcomes: dict[str, Outcome] = {}
    occupied: set[int] = set()
    for match in state.draw.matches:
        item = progress.get(match.identifier, MatchProgress(match.identifier))
        ready = _ready(match, outcomes, state.draw)
        players = tuple(_resolve(source, outcomes) for source in match.slots)
        present = [player for player in players if player is not None]
        if item.status in {"in_progress", "completed"} and (
            not ready or len(present) != len(match.slots)
        ):
            raise ValueError(
                f"Match {match.identifier} cannot start before both players are ready."
            )
        if item.status == "completed":
            if (
                type(item.winner_index) is not int
                or item.winner_index not in present
                or item.table_number is not None
            ):
                raise ValueError(f"Match {match.identifier} has an invalid result.")
            outcomes[match.identifier] = (
                item.winner_index,
                next(player for player in present if player != item.winner_index),
            )
        elif item.status in {"forfeit", "no_contest"}:
            _validate_forfeit(item, present, ready, state)
            outcomes[match.identifier] = (item.winner_index, None)
        elif item.status == "in_progress":
            _validate_active(item, present, state, occupied)
        elif ready:
            if any(source.empty for source in match.slots):
                outcomes[match.identifier] = (present[0] if present else None, None)
                continue
            eligible = [player for player in present if player not in state.withdrawn]
            if len(eligible) < len(match.slots):
                outcomes[match.identifier] = (eligible[0] if eligible else None, None)
    return outcomes


def _validate_forfeit(
    item: MatchProgress, present: list[int], ready: bool, state: TournamentState
) -> None:
    if not ready or item.table_number is not None or not state.withdrawn:
        raise ValueError("Invalid automatic match resolution.")
    if item.status == "no_contest":
        if item.winner_index is not None or any(p not in state.withdrawn for p in present):
            raise ValueError("A match without a winner cannot contain eligible players.")
    elif type(item.winner_index) is not int or item.winner_index not in present:
        raise ValueError("A forfeit winner must be a participant.")
    elif any(p != item.winner_index and p not in state.withdrawn for p in present):
        raise ValueError("A forfeit cannot discard an eligible opponent.")


def validate_tournament(state: TournamentState) -> None:
    """Reject invalid parameters, broken brackets, and impossible progress."""
    _validate_draw(state.draw)
    _validate_names(state.entry_names)
    if Counter(state.entry_names) != Counter(state.draw.names):
        raise ValueError("Setup players must match the players in the bracket.")
    if type(state.draw_locked) is not bool:
        raise ValueError("The draw-lock flag must be true or false.")
    _validate_tables(state)
    if len(set(state.withdrawn)) != len(state.withdrawn) or any(
        type(index) is not int or not 0 <= index < len(state.draw.names)
        for index in state.withdrawn
    ):
        raise ValueError("Invalid withdrawn participant indices.")
    resolved_outcomes(state)
    _validate_holds(state)


def _validate_holds(state: TournamentState) -> None:
    if len(set(state.on_hold)) != len(state.on_hold) or any(
        type(index) is not int or not 0 <= index < len(state.draw.names) for index in state.on_hold
    ):
        raise ValueError("Invalid held participant indices.")
    if state.on_hold and any(index not in eligible_players(state) for index in state.on_hold):
        raise ValueError("Only eligible participants can be on hold.")
    if state.hold_started_at_ms and (
        len(state.hold_started_at_ms) != len(state.on_hold)
        or any(
            value is not None and (type(value) is not int or value < 0)
            for value in state.hold_started_at_ms
        )
    ):
        raise ValueError("Hold timestamps must match held participants.")


def hold_start_ms(state: TournamentState, player_index: int) -> int | None:
    """Return the hold start timestamp in ms for one held participant, if recorded."""
    if player_index not in state.on_hold or len(state.hold_started_at_ms) != len(state.on_hold):
        return None
    return state.hold_started_at_ms[state.on_hold.index(player_index)]


def match_players(state: TournamentState, match_id: str) -> tuple[int | None, int | None]:
    """Resolve the two player indexes for an existing match, including byes."""
    match = next((match for match in state.draw.matches if match.identifier == match_id), None)
    if match is None:
        raise ValueError("Unknown match.")
    outcomes = resolved_outcomes(state)
    return _resolve(match.slots[0], outcomes), _resolve(match.slots[1], outcomes)


def _players_available(
    match: PreviewMatch, outcomes: dict[str, Outcome], on_hold: tuple[int, ...]
) -> bool:
    players = tuple(_resolve(source, outcomes) for source in match.slots)
    return all(player is not None and player not in on_hold for player in players)


def ready_matches(state: TournamentState) -> tuple[PreviewMatch, ...]:
    """Return pending matches with two resolved players and eligible dependencies."""
    outcomes = resolved_outcomes(state)
    progress = _progress_by_id(state)
    return tuple(
        match
        for match in state.draw.matches
        if progress.get(match.identifier, MatchProgress(match.identifier)).status == "pending"
        and match.identifier not in outcomes
        and _ready(match, outcomes, state.draw)
        and _players_available(match, outcomes, state.on_hold)
    )


def record_result(state: TournamentState, match_id: str, winner_index: int) -> TournamentState:
    """Complete an active match without mutating its snapshot or earlier results."""
    validate_tournament(state)
    active = next((item for item in state.progress if item.match_id == match_id), None)
    if active is None or active.status != "in_progress":
        raise ValueError("Only a match in progress can have its result recorded.")
    if type(winner_index) is not int or winner_index not in match_players(state, match_id):
        raise ValueError("Choose one of this match's players as the winner.")
    completed = _finish_match(active, winner_index, "completed")
    result = replace(
        state, progress=tuple(completed if item == active else item for item in state.progress)
    )
    result = _prune_hold(_settle_withdrawals(result))
    validate_tournament(result)
    return result


def _finish_match(active: MatchProgress, winner_index: int, status: str) -> MatchProgress:
    return replace(
        active,
        status=status,
        winner_index=winner_index,
        table_number=None,
        finished_at_ms=max(active.started_at_ms, time_ns() // 1_000_000)
        if active.started_at_ms is not None
        else None,
    )


def champion_index(state: TournamentState) -> int | None:
    """Return the champion only once the applicable final has been completed."""
    outcomes = resolved_outcomes(state)
    if state.draw.tournament_format == "Single Elimination":
        return outcomes.get(state.draw.matches[-1].identifier, (None, None))[0]
    if "RESET" in outcomes:
        return outcomes["RESET"][0]
    if "GF" in outcomes:
        final = next(match for match in state.draw.matches if match.identifier == "GF")
        if outcomes["GF"][0] == _resolve(final.slots[0], outcomes):
            return outcomes["GF"][0]
    return None


def tournament_finished(state: TournamentState) -> bool:
    """Distinguish an unfinished tournament from completion without a winner."""
    outcomes = resolved_outcomes(state)
    if state.draw.tournament_format == "Single Elimination":
        return state.draw.matches[-1].identifier in outcomes
    return "RESET" in outcomes or (
        "GF" in outcomes
        and not _ready(
            next(m for m in state.draw.matches if m.identifier == "RESET"), outcomes, state.draw
        )
    )


def eligible_players(state: TournamentState) -> tuple[int, ...]:
    """Return stable indices of participants who have not left or been eliminated."""
    if tournament_finished(state):
        return ()
    losses: Counter[int] = Counter()
    for winner, loser in resolved_outcomes(state).values():
        if winner is not None and loser is not None:
            losses[loser] += 1
    limit = 1 if state.draw.tournament_format == "Single Elimination" else 2
    return tuple(
        index
        for index in range(len(state.draw.names))
        if index not in state.withdrawn and losses[index] < limit
    )


def _settle_withdrawals(state: TournamentState) -> TournamentState:
    if not state.withdrawn:
        return state
    outcomes = resolved_outcomes(state)
    progress = {item.match_id: item for item in state.progress}
    for match in state.draw.matches:
        if (
            match.identifier in progress
            or match.identifier not in outcomes
            or any(source.empty for source in match.slots)
        ):
            continue
        players = [_resolve(source, outcomes) for source in match.slots]
        affected = any(player in state.withdrawn for player in players) or any(
            source.match_id in progress
            and progress[source.match_id].status in {"forfeit", "no_contest"}
            and _resolve(source, outcomes) is None
            for source in match.slots
        )
        if affected:
            winner = outcomes[match.identifier][0]
            progress[match.identifier] = MatchProgress(
                match.identifier, "forfeit" if winner is not None else "no_contest", winner
            )
    return replace(state, progress=tuple(progress.values()))


def _aligned_hold_starts(state: TournamentState) -> tuple[int | None, ...]:
    if len(state.hold_started_at_ms) == len(state.on_hold):
        return state.hold_started_at_ms
    return (None,) * len(state.on_hold)


def _prune_hold(state: TournamentState) -> TournamentState:
    if not state.on_hold:
        return state
    eligible = set(eligible_players(state))
    starts = _aligned_hold_starts(state)
    kept = [
        (index, start)
        for index, start in zip(state.on_hold, starts, strict=True)
        if index in eligible
    ]
    return replace(
        state,
        on_hold=tuple(index for index, _ in kept),
        hold_started_at_ms=tuple(start for _, start in kept) if state.hold_started_at_ms else (),
    )


def hold_player(state: TournamentState, player_index: int) -> TournamentState:
    """Pause table assignments for one eligible participant, freeing any active table."""
    validate_tournament(state)
    if type(player_index) is not int or player_index not in eligible_players(state):
        raise ValueError("Choose a participant who is still competing.")
    if player_index in state.on_hold:
        raise ValueError("This player is already on hold.")
    progress = tuple(
        item
        for item in state.progress
        if not (
            item.status == "in_progress" and player_index in match_players(state, item.match_id)
        )
    )
    updated = replace(
        state,
        on_hold=(*state.on_hold, player_index),
        hold_started_at_ms=(*_aligned_hold_starts(state), time_ns() // 1_000_000),
        progress=progress,
        draw_locked=True,
    )
    validate_tournament(updated)
    return updated


def resume_player(state: TournamentState, player_index: int) -> TournamentState:
    """Return a held participant to automatic table scheduling."""
    validate_tournament(state)
    if type(player_index) is not int or player_index not in state.on_hold:
        raise ValueError("Choose a participant who is currently on hold.")
    starts = _aligned_hold_starts(state)
    kept = [
        (index, start)
        for index, start in zip(state.on_hold, starts, strict=True)
        if index != player_index
    ]
    updated = replace(
        state,
        on_hold=tuple(index for index, _ in kept),
        hold_started_at_ms=tuple(start for _, start in kept) if kept else (),
    )
    validate_tournament(updated)
    return updated


def withdraw_player(state: TournamentState, player_index: int) -> TournamentState:
    """Withdraw one eligible participant and resolve resulting forfeits atomically."""
    validate_tournament(state)
    if type(player_index) is not int or player_index not in eligible_players(state):
        raise ValueError("Choose a participant who is still competing.")
    progress = []
    for item in state.progress:
        if item.status == "in_progress":
            players = match_players(state, item.match_id)
            if player_index in players:
                winner = next(index for index in players if index != player_index)
                assert winner is not None
                item = _finish_match(item, winner, "forfeit")
        progress.append(item)
    updated = replace(
        state,
        withdrawn=(*state.withdrawn, player_index),
        progress=tuple(progress),
        draw_locked=True,
    )
    updated = _prune_hold(_settle_withdrawals(updated))
    validate_tournament(updated)
    return updated
