from dataclasses import replace
from typing import Any

import pytest

from bracket_preview import build_preview
from tournament_state import (
    MatchProgress,
    TableLabel,
    TournamentState,
    champion_index,
    match_players,
    ready_matches,
    record_result,
    resolved_outcomes,
    validate_tournament,
)


@pytest.fixture
def state() -> TournamentState:
    draw = build_preview(["Alice", "Bob", "Carol", "Dana"], "Single Elimination")
    return TournamentState(draw, tuple(reversed(draw.names)), 4)


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination"])
def test_withdrawal_preserves_results_and_excludes_player(format_: str) -> None:
    from table_scheduler import schedule_tables
    from tournament_state import eligible_players, withdraw_player

    draw = build_preview(["A", "B", "C", "D"], format_)
    state = schedule_tables(TournamentState(draw, draw.names, 2)).state
    state = record_result(state, "W1", 0)
    before = state.progress[0]
    state = withdraw_player(state, 0)
    assert before in state.progress
    assert 0 not in eligible_players(state)
    while champion_index(state) is None:
        state = schedule_tables(state).state
        active = next(item for item in state.progress if item.status == "in_progress")
        players = match_players(state, active.match_id)
        assert 0 not in players
        assert players[0] is not None
        state = record_result(state, active.match_id, players[0])
    validate_tournament(state)


def test_withdrawal_resolves_active_match_and_rejects_repeat(state: TournamentState) -> None:
    from table_scheduler import schedule_tables
    from tournament_state import withdraw_player

    state = schedule_tables(state).state
    updated = withdraw_player(state, 0)
    match = next(item for item in updated.progress if item.match_id == "W1")
    assert match.status == "forfeit"
    assert match.winner_index == 1
    assert match.table_number is None
    assert state.progress[1] in updated.progress
    with pytest.raises(ValueError):
        withdraw_player(updated, 0)


def test_withdrawal_waits_for_feeder_and_keeps_historical_bye() -> None:
    from table_scheduler import schedule_tables
    from tournament_state import withdraw_player

    draw = build_preview(["A", "B", "Bye player"], "Double Elimination")
    state = schedule_tables(TournamentState(draw, draw.names, 1)).state
    state = record_result(state, "W1", 0)
    state = schedule_tables(state).state
    state = record_result(state, "W3", 2)
    state = withdraw_player(state, 2)
    assert match_players(state, "W3") == (0, 2)
    assert resolved_outcomes(state)["W3"] == (2, 0)
    validate_tournament(state)


def test_withdrawal_does_not_advance_before_opponent_is_known(state: TournamentState) -> None:
    from table_scheduler import schedule_tables
    from tournament_state import withdraw_player

    state = schedule_tables(state).state
    state = record_result(state, "W1", 0)
    state = withdraw_player(state, 0)
    assert "W3" not in resolved_outcomes(state)
    expected_winner = 2
    state = record_result(state, "W2", expected_winner)
    assert champion_index(state) == expected_winner
    assert next(item for item in state.progress if item.match_id == "W3").status == "forfeit"


@pytest.mark.parametrize("index", [-1, 99, True])
def test_withdrawal_rejects_invalid_indices(state: TournamentState, index: int) -> None:
    from tournament_state import withdraw_player

    with pytest.raises(ValueError):
        withdraw_player(state, index)


@pytest.mark.parametrize("lower_wins", [False, True])
@pytest.mark.parametrize("withdrawn", [0, 1])
def test_withdrawal_in_double_final_or_reset(lower_wins: bool, withdrawn: int) -> None:
    from table_scheduler import schedule_tables
    from tournament_state import tournament_finished, withdraw_player

    draw = build_preview(["A", "B"], "Double Elimination")
    state = schedule_tables(TournamentState(draw, draw.names, 1)).state
    state = schedule_tables(record_result(state, "W1", 0)).state
    if lower_wins:
        state = schedule_tables(record_result(state, "GF", 1)).state
    state = withdraw_player(state, withdrawn)
    assert tournament_finished(state)
    assert champion_index(state) == 1 - withdrawn
    assert not ready_matches(state)


def test_record_result_releases_table_and_unlocks_next_match(state: TournamentState) -> None:
    active = replace(
        state,
        draw_locked=True,
        progress=(
            MatchProgress("W1", "in_progress", table_number=1),
            MatchProgress("W2", "completed", winner_index=2),
        ),
    )
    completed = record_result(active, "W1", 1)
    assert completed.progress[0] == MatchProgress("W1", "completed", winner_index=1)
    assert completed.draw_locked
    assert match_players(completed, "W3") == (1, 2)
    assert [match.identifier for match in ready_matches(completed)] == ["W3"]
    assert active.progress[0].table_number == 1


@pytest.mark.parametrize("match_id, winner", [("missing", 0), ("W2", 0), ("W1", 2), ("W1", True)])
def test_record_result_rejects_invalid_selection(
    state: TournamentState, match_id: str, winner: int
) -> None:
    active = replace(
        state, draw_locked=True, progress=(MatchProgress("W1", "in_progress", table_number=1),)
    )
    with pytest.raises(ValueError):
        record_result(active, match_id, winner)


def test_completed_result_cannot_be_overwritten(state: TournamentState) -> None:
    completed = replace(
        state, draw_locked=True, progress=(MatchProgress("W1", "completed", winner_index=0),)
    )
    with pytest.raises(ValueError):
        record_result(completed, "W1", 1)


def test_duplicate_names_use_player_indexes() -> None:
    draw = build_preview(["Same", "Same"], "Single Elimination")
    state = TournamentState(
        draw, draw.names, 1, (MatchProgress("W1", "in_progress", table_number=1),), draw_locked=True
    )
    assert record_result(state, "W1", 1).progress[0].winner_index == 1


def test_unknown_match_players_are_rejected(state: TournamentState) -> None:
    with pytest.raises(ValueError):
        match_players(state, "missing")


@pytest.mark.parametrize("lower_wins", [False, True])
def test_champion_waits_for_applicable_final(lower_wins: bool) -> None:
    draw = build_preview(["Alice", "Bob"], "Double Elimination")
    state = TournamentState(
        draw,
        draw.names,
        1,
        (
            MatchProgress("W1", "completed", winner_index=0),
            MatchProgress("GF", "in_progress", table_number=1),
        ),
        draw_locked=True,
    )
    assert champion_index(state) is None
    state = record_result(state, "GF", int(lower_wins))
    assert champion_index(state) == (None if lower_wins else 0)
    if lower_wins:
        state = replace(
            state, progress=(*state.progress, MatchProgress("RESET", "in_progress", table_number=1))
        )
        assert champion_index(record_result(state, "RESET", 1)) == 1


def test_ready_matches_rejects_invalid_progress(state: TournamentState) -> None:
    invalid = replace(state, progress=(MatchProgress("missing"),))
    with pytest.raises(ValueError):
        ready_matches(invalid)


@pytest.mark.parametrize("count", range(2, 65))
@pytest.mark.parametrize("tournament_format", ["Single Elimination", "Double Elimination"])
def test_valid_new_tournament(count: int, tournament_format: str) -> None:
    draw = build_preview([f"Player {i}" for i in range(count)], tournament_format)
    validate_tournament(TournamentState(draw, draw.names, 1))


def test_resolves_completed_matches_and_automatic_byes() -> None:
    draw = build_preview(["Alice", "Bob", "Carol"], "Single Elimination")
    state = TournamentState(
        draw,
        draw.names,
        1,
        progress=(MatchProgress("W1", "completed", winner_index=1),),
        draw_locked=True,
    )
    assert resolved_outcomes(state) == {"W1": (1, 0), "W2": (2, None)}


def test_in_progress_table_and_custom_label_are_valid(state: TournamentState) -> None:
    active = replace(
        state,
        progress=(MatchProgress("W1", "in_progress", table_number=3),),
        table_labels=(TableLabel(3, "Feature table"),),
        draw_locked=True,
    )
    validate_tournament(active)
    assert resolved_outcomes(active) == {}


@pytest.mark.parametrize("winner", [0, 1])
def test_double_final_allows_reset_only_after_losers_finalist_wins(winner: int) -> None:
    draw = build_preview(["Alice", "Bob"], "Double Elimination")
    state = TournamentState(
        draw,
        draw.names,
        1,
        progress=(
            MatchProgress("W1", "completed", winner_index=0),
            MatchProgress("GF", "completed", winner_index=winner),
            MatchProgress("RESET", "in_progress", table_number=1),
        ),
        draw_locked=True,
    )
    if winner == 1:
        validate_tournament(state)
    else:
        with pytest.raises(ValueError):
            validate_tournament(state)


@pytest.mark.parametrize(
    "changes",
    [
        {"table_count": 0},
        {"table_count": True},
        {"table_count": 31},
        {"table_count": 2**31},
        {"entry_names": ("Alice", "Bob")},
        {"draw_locked": 1},
        {"table_labels": (TableLabel(0, "Bad"),)},
        {"table_labels": (TableLabel(5, "Bad"),)},
        {"table_labels": (TableLabel(1, " "),)},
        {"table_labels": (TableLabel(1, "A"), TableLabel(1, "B"))},
        {"progress": (MatchProgress("unknown", "completed", winner_index=0),)},
        {"progress": (MatchProgress("W1", "unknown"),)},
        {"progress": (MatchProgress("W1", "pending", winner_index=0),)},
        {"progress": (MatchProgress("W1", "pending", table_number=1),)},
        {"progress": (MatchProgress("W1", "in_progress", table_number=1),)},
    ],
)
def test_rejects_invalid_tournament_parameters(
    state: TournamentState, changes: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        validate_tournament(replace(state, **changes))


@pytest.mark.parametrize(
    "progress",
    [
        (MatchProgress("W1", "completed", winner_index=2),),
        (MatchProgress("W1", "completed", winner_index=True),),
        (MatchProgress("W1", "completed"),),
        (MatchProgress("W1", "completed", winner_index=0, table_number=1),),
        (MatchProgress("W1", "in_progress"),),
        (MatchProgress("W1", "in_progress", table_number=5),),
        (MatchProgress("W1", "in_progress", table_number=True),),
        (MatchProgress("W1", "in_progress", winner_index=0, table_number=1),),
        (MatchProgress("W3", "completed", winner_index=0),),
        (MatchProgress("W3", "in_progress", table_number=1),),
        (MatchProgress("W1", "pending"), MatchProgress("W1", "pending")),
        (
            MatchProgress("W1", "in_progress", table_number=1),
            MatchProgress("W2", "in_progress", table_number=1),
        ),
    ],
)
def test_rejects_inconsistent_progress(
    state: TournamentState, progress: tuple[MatchProgress, ...]
) -> None:
    with pytest.raises(ValueError):
        validate_tournament(replace(state, progress=progress, draw_locked=True))


def test_cannot_record_a_result_for_an_automatic_bye() -> None:
    draw = build_preview(["Alice", "Bob", "Carol"], "Single Elimination")
    state = TournamentState(
        draw,
        draw.names,
        1,
        progress=(MatchProgress("W2", "completed", winner_index=2),),
        draw_locked=True,
    )
    with pytest.raises(ValueError):
        resolved_outcomes(state)


def test_completed_final_and_locked_draw_without_results_are_valid(state: TournamentState) -> None:
    progress = (
        MatchProgress("W1", "completed", winner_index=0),
        MatchProgress("W2", "completed", winner_index=3),
        MatchProgress("W3", "completed", winner_index=3),
    )
    finished = replace(state, progress=progress, draw_locked=True)
    validate_tournament(finished)
    assert resolved_outcomes(finished)["W3"] == (3, 0)
    validate_tournament(replace(state, draw_locked=True))


def test_hold_player_pauses_active_match_and_excludes_from_ready_matches(
    state: TournamentState,
) -> None:
    from tournament_state import hold_player, resume_player

    active = replace(
        state,
        progress=(MatchProgress("W1", "in_progress", table_number=1, started_at_ms=1000),),
        draw_locked=True,
    )
    held = hold_player(active, 0)
    assert held.on_hold == (0,)
    assert held.progress == ()
    assert [match.identifier for match in ready_matches(held)] == ["W2"]
    resumed = resume_player(held, 0)
    assert resumed.on_hold == ()
    assert [match.identifier for match in ready_matches(resumed)] == ["W1", "W2"]


def test_hold_validation_and_pruning_on_withdrawal_and_completion(state: TournamentState) -> None:
    from tournament_state import hold_player, resume_player, withdraw_player

    target = 2
    held = hold_player(state, target)
    with pytest.raises(ValueError, match="already on hold"):
        hold_player(held, target)
    with pytest.raises(ValueError, match="currently on hold"):
        resume_player(state, target)
    with pytest.raises(ValueError, match="cannot occupy a table"):
        validate_tournament(
            replace(
                held,
                progress=(MatchProgress("W2", "in_progress", table_number=1),),
                draw_locked=True,
            )
        )
    with pytest.raises(ValueError, match="Invalid held"):
        validate_tournament(replace(state, on_hold=(target, target)))
    withdrawn = withdraw_player(held, target)
    assert withdrawn.on_hold == ()
    assert target in withdrawn.withdrawn
    two_player = TournamentState(
        build_preview(["A", "B"], "Single Elimination"), ("A", "B"), 1, draw_locked=True
    )
    with pytest.raises(ValueError, match="Only eligible"):
        validate_tournament(
            replace(
                two_player,
                progress=(MatchProgress("W1", "completed", winner_index=0),),
                on_hold=(0,),
            )
        )


@pytest.mark.parametrize("start, finish", [(-1, None), (True, None), (None, 1), (10, 9)])
def test_invalid_match_timing_is_rejected(
    state: TournamentState, start: int | None, finish: int | None
) -> None:
    progress = MatchProgress(
        "W1", "completed", winner_index=0, started_at_ms=start, finished_at_ms=finish
    )
    with pytest.raises(ValueError, match="timestamp|finish"):
        validate_tournament(replace(state, progress=(progress,), draw_locked=True))
