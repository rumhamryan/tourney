from collections.abc import Iterator
from dataclasses import replace
from unittest.mock import patch

import pytest

from chip_tournament import (
    ChipTournament,
    champion_index,
    record_result,
    resume_tournament,
    start_tournament,
    validate_tournament,
)


def _finish_round(state: ChipTournament) -> ChipTournament:
    for match in state.rounds[-1].matches:
        state = record_result(state, match.identifier, match.players[0])
    return state


def _all_pairs(players: tuple[int, ...]) -> Iterator[tuple[tuple[int, int], ...]]:
    if not players:
        yield ()
        return
    for index in range(1, len(players)):
        remaining = players[1:index] + players[index + 1 :]
        for pairs in _all_pairs(remaining):
            yield ((players[0], players[index]), *pairs)


def _draw_cost(
    pairs: tuple[tuple[int, int], ...],
    bye: int | None,
    previous: dict[int, int],
    last_bye: int | None,
) -> tuple[int, int]:
    repeats = sum(
        previous.get(first) == second or previous.get(second) == first for first, second in pairs
    )
    return repeats, int(bye is not None and bye == last_bye)


def _assert_best_available_round(state: ChipTournament) -> None:
    previous: dict[int, int] = {}
    for round_ in state.rounds[:-1]:
        for match in round_.matches:
            if match.disposition == "played" and match.winner_index is not None:
                first, second = match.players
                previous[first], previous[second] = second, first
    current = state.rounds[-1]
    alive = tuple(index for index, player in enumerate(state.players) if player.chips > 0)
    counts = [
        player.byes - int(index == current.bye_index) for index, player in enumerate(state.players)
    ]
    candidates: list[int | None] = (
        [index for index in alive if counts[index] == min(counts[p] for p in alive)]
        if len(alive) % 2
        else [None]
    )
    assert current.bye_index in candidates
    last_bye = state.rounds[-2].bye_index
    best = min(
        _draw_cost(pairs, bye, previous, last_bye)
        for bye in candidates
        for pairs in _all_pairs(tuple(index for index in alive if index != bye))
    )
    actual = _draw_cost(
        tuple(match.players for match in current.matches), current.bye_index, previous, last_bye
    )
    assert actual == best


@pytest.mark.parametrize("count", [2, 3, 5, 6, 7, 8])
def test_draw_is_optimal_among_fair_byes_as_players_are_eliminated(count: int) -> None:
    state = start_tournament(
        [str(index) for index in range(count)], [1 + index % 3 for index in range(count)], count
    )
    while champion_index(state) is None:
        state = _finish_round(state)
        if champion_index(state) is None:
            _assert_best_available_round(state)


def test_next_round_avoids_previous_opponents() -> None:
    state = start_tournament(["A", "B", "C", "D"], [3] * 4, 2)
    original = {frozenset(match.players) for match in state.rounds[-1].matches}
    state = _finish_round(state)
    assert all(frozenset(match.players) not in original for match in state.rounds[-1].matches)


@pytest.mark.parametrize("count", [3, 5, 7, 64])
def test_rematches_are_avoided_across_byes_and_byes_stay_balanced(count: int) -> None:
    state = start_tournament([str(index) for index in range(count)], [10] * count, min(count, 30))
    previous: dict[int, int] = {}
    for _ in range(6):
        for match in state.rounds[-1].matches:
            first, second = match.players
            assert previous.get(first) != second
            assert previous.get(second) != first
        for match in state.rounds[-1].matches:
            first, second = match.players
            previous[first], previous[second] = second, first
        byes = [player.byes for player in state.players]
        assert max(byes) - min(byes) <= 1
        state = _finish_round(state)


def test_equally_fair_bye_candidates_rotate_instead_of_back_to_back_byes() -> None:
    state = start_tournament(["A", "B", "C", "D", "E"], [10] * 5, 5)
    for _ in range(4):
        state = _finish_round(state)
    previous_bye = state.rounds[-1].bye_index
    assert previous_bye is not None
    with patch("chip_tournament.choice", return_value=previous_bye):
        updated = _finish_round(state)
    assert updated.rounds[-1].bye_index != previous_bye
    assert sorted(player.byes for player in updated.players) == [1, 1, 1, 1, 2]


def test_two_survivors_can_repeat_when_no_alternative_exists() -> None:
    state = start_tournament(["A", "B"], [3, 3], 1)
    first = state.rounds[-1].matches[0].players
    state = _finish_round(state)
    assert state.rounds[-1].matches[0].players == first
    validate_tournament(state)


@pytest.fixture(autouse=True)
def deterministic_pairing() -> Iterator[None]:
    with (
        patch("chip_tournament.shuffle", side_effect=lambda players: None),
        patch("chip_tournament.choice", side_effect=lambda players: players[0]),
    ):
        yield


def test_start_pairs_once_per_round_and_respects_table_capacity() -> None:
    state = start_tournament(["A", "B", "C", "D", "E"], [3] * 5, 1)
    round_ = state.rounds[-1]
    assert round_.number == 1
    assert round_.bye_index == 0
    assert [match.players for match in round_.matches] == [(1, 2), (3, 4)]
    assert [match.table_number for match in round_.matches] == [1, None]
    assert [player.chips for player in state.players] == [3] * 5
    validate_tournament(state)


def test_withdrawal_forfeits_all_chips_and_preserves_other_play() -> None:
    from chip_tournament import withdraw_player

    state = start_tournament(["A", "B", "C", "D"], [3] * 4, 2)
    updated = withdraw_player(state, 0)
    assert updated.players[0].chips == 0
    assert updated.players[0].withdrawn_round == 1
    assert updated.players[1].chips == state.players[1].chips
    match = updated.rounds[0].matches[0]
    assert match.disposition == "forfeit"
    assert match.started_at_ms is not None
    assert match.finished_at_ms is not None
    assert match.winner_index == 1
    assert match.table_number is None
    assert updated.rounds[0].matches[1] == state.rounds[0].matches[1]
    updated = record_result(updated, "R1M2", 2)
    assert all(0 not in match.players for match in updated.rounds[-1].matches)
    validate_tournament(updated)


def test_withdrawal_declares_chip_champion_and_undo_input_is_unchanged() -> None:
    from chip_tournament import withdraw_player

    state = start_tournament(["Same", "Same"], [4, 4], 1)
    updated = withdraw_player(state, 0)
    assert champion_index(updated) == 1
    assert updated.players[0].chips == 0
    assert state.players[0].chips == state.players[0].starting_chips
    assert updated.rounds[-1].matches[0].table_number is None
    with pytest.raises(ValueError):
        withdraw_player(updated, 1)


def test_withdrawal_during_bye_preserves_round_and_bye_count() -> None:
    from chip_tournament import withdraw_player

    state = start_tournament(["A", "B", "C"], [3] * 3, 1)
    updated = withdraw_player(state, 0)
    assert updated.rounds == state.rounds
    assert updated.players[0].byes == state.players[0].byes
    assert updated.players[0].forfeited_chips == state.players[0].chips
    updated = record_result(updated, "R1M1", 1)
    assert updated.rounds[-1].bye_index is None
    assert updated.rounds[-1].matches[0].players == (1, 2)
    validate_tournament(updated)


def test_withdrawal_after_completed_match_preserves_loss_accounting() -> None:
    from chip_tournament import withdraw_player

    state = start_tournament(["A", "B", "C", "D"], [3] * 4, 1)
    state = record_result(state, "R1M1", 1)
    updated = withdraw_player(state, 0)
    assert updated.players[0].forfeited_chips == state.players[0].chips
    assert updated.rounds == state.rounds
    updated = record_result(updated, "R1M2", 2)
    validate_tournament(updated)


def test_withdrawal_from_waiting_chip_match_does_not_move_active_table() -> None:
    from chip_tournament import withdraw_player

    state = start_tournament(["A", "B", "C", "D"], [2] * 4, 1)
    updated = withdraw_player(state, 2)
    assert updated.rounds[-1].matches[0] == state.rounds[-1].matches[0]
    assert updated.rounds[-1].matches[1].winner_index == state.rounds[-1].matches[1].players[1]
    assert updated.players[2].chips == 0


@pytest.mark.parametrize("index", [-1, 99, True])
def test_withdrawal_rejects_invalid_chip_player(index: int) -> None:
    from chip_tournament import withdraw_player

    state = start_tournament(["A", "B"], [2, 2], 1)
    with pytest.raises(ValueError):
        withdraw_player(state, index)


def test_result_removes_one_chip_and_dispatches_waiting_match_without_new_round() -> None:
    original = start_tournament(["Same"] * 6, [2] * 6, 2)
    state = record_result(original, "R1M1", 1)
    assert state.players[0].chips == 1
    assert state.players[1].chips == original.players[1].chips
    assert original.players[0].chips == state.players[0].chips + 1
    assert len(state.rounds) == 1
    assert state.rounds[-1].matches[0].winner_index == 1
    assert state.rounds[-1].matches[0].table_number is None
    assert state.rounds[-1].matches[1] == original.rounds[-1].matches[1]
    assert state.rounds[-1].matches[2].table_number == 1


def test_round_waits_for_all_matches_then_reshuffles_survivors() -> None:
    state = start_tournament(["A", "B", "C", "D"], [1] * 4, 2)
    state = record_result(state, "R1M1", 0)
    assert state.players[1].chips == 0
    assert len(state.rounds) == 1
    with patch("chip_tournament.shuffle") as shuffled:
        state = record_result(state, "R1M2", 2)
    shuffled.assert_called_once()
    expected_rounds = 2
    assert len(state.rounds) == expected_rounds
    assert state.rounds[-1].matches[0].players == (0, 2)
    assert all(
        player not in {1, 3} for match in state.rounds[-1].matches for player in match.players
    )


def test_odd_rounds_distribute_byes_fairly_without_chip_loss() -> None:
    starting_chips = 10
    state = start_tournament(["A", "B", "C"], [starting_chips] * 3, 1)
    completed = 8
    for _ in range(completed):
        match = state.rounds[-1].matches[0]
        state = record_result(state, match.identifier, match.players[0])
    assert [player.byes for player in state.players] == [3] * 3
    assert sum(player.chips for player in state.players) == 3 * starting_chips - completed


@pytest.mark.parametrize("count", [2, 3, 5, 8, 64])
@pytest.mark.parametrize("tables", [1, 6, 30])
def test_tournament_finishes_without_player_or_table_conflicts(count: int, tables: int) -> None:
    state = start_tournament(["Same"] * count, [2] * count, tables)
    results = 0
    while champion_index(state) is None:
        active = [match for match in state.rounds[-1].matches if match.table_number is not None]
        assert active
        assert len({match.table_number for match in active}) == len(active)
        assert len({player for match in active for player in match.players}) == 2 * len(active)
        match = active[-1]
        state = record_result(state, match.identifier, match.players[0])
        results += 1
        assert results < 2 * count
        validate_tournament(state)
    assert sum(player.chips > 0 for player in state.players) == 1
    assert all(match.table_number is None for match in state.rounds[-1].matches)
    assert results == 2 * count - sum(player.chips for player in state.players)
    assert resume_tournament(state) == state


@pytest.mark.parametrize(
    "identifier, winner", [("missing", 0), ("R1M2", 2), ("R1M1", 9), ("R1M1", True)]
)
def test_invalid_results_are_rejected(identifier: str, winner: int) -> None:
    state = start_tournament(["A", "B", "C", "D"], [2] * 4, 1)
    with pytest.raises(ValueError):
        record_result(state, identifier, winner)


def test_completed_result_cannot_be_changed() -> None:
    state = start_tournament(["A", "B"], [1, 1], 1)
    state = record_result(state, "R1M1", 0)
    assert champion_index(state) == 0
    with pytest.raises(ValueError):
        record_result(state, "R1M1", 1)


@pytest.mark.parametrize(
    "counts, tables",
    [([0, 1], 1), ([11, 1], 1), ([True, 1], 1), ([1], 1), ([1, 1], 0), ([1, 1], 31)],
)
def test_invalid_setup_is_rejected(counts: list[int], tables: int) -> None:
    with pytest.raises(ValueError):
        start_tournament(["A", "B"], counts, tables)


def test_ten_chip_limit_is_accepted_and_cannot_be_exceeded_by_saved_state() -> None:
    maximum = 10
    state = start_tournament(["A", "B"], [maximum, 1], 1)
    assert state.players[0].chips == maximum
    invalid_player = replace(state.players[0], starting_chips=11, chips=11)
    with pytest.raises(ValueError, match="10"):
        validate_tournament(replace(state, players=(invalid_player, state.players[1])))


def test_validation_rejects_chip_counts_that_disagree_with_results() -> None:
    state = start_tournament(["A", "B"], [2, 2], 1)
    state = replace(state, players=(replace(state.players[0], chips=1), state.players[1]))
    with pytest.raises(ValueError):
        validate_tournament(state)


def test_resume_preserves_draw_and_running_tables() -> None:
    state = start_tournament(["A", "B", "C", "D"], [2] * 4, 2)
    with patch("chip_tournament.shuffle") as shuffled:
        resumed = resume_tournament(state)
    shuffled.assert_not_called()
    assert resumed == state


def test_timer_waits_for_table_and_completed_time_survives_dispatch() -> None:
    started, finished = 1_000_000, 1_065_000
    with patch("chip_tournament.time_ns", return_value=started * 1_000_000):
        state = start_tournament(["A", "B", "C", "D"], [2] * 4, 1)
    first, waiting = state.rounds[0].matches
    assert first.started_at_ms == started
    assert waiting.started_at_ms is None
    assert resume_tournament(state) == state
    with patch("chip_tournament.time_ns", return_value=finished * 1_000_000):
        updated = record_result(state, first.identifier, first.players[0])
    completed, dispatched = updated.rounds[0].matches
    assert completed.started_at_ms == first.started_at_ms
    assert completed.finished_at_ms == finished
    assert dispatched.started_at_ms == finished
    assert dispatched.finished_at_ms is None


def test_hold_active_chip_player_frees_table_and_dispatches_waiting_match() -> None:
    from chip_tournament import hold_player, resume_player

    state = start_tournament(["A", "B", "C", "D"], [2] * 4, 1)
    first, second = state.rounds[0].matches
    assert first.table_number == 1 and second.table_number is None
    held_player = first.players[0]

    held = hold_player(state, held_player)
    paused, active = held.rounds[0].matches
    assert held.players[held_player].on_hold is True
    assert paused.table_number is None and paused.started_at_ms is None
    assert active.table_number == 1

    # Finishing the active match keeps the held match off the table until resumed.
    after_result = record_result(held, active.identifier, active.players[0])
    assert after_result.rounds[0].matches[0].table_number is None
    assert len(after_result.rounds) == 1

    resumed = resume_player(after_result, held_player)
    assert resumed.players[held_player].on_hold is False
    assert resumed.rounds[0].matches[0].table_number == 1


def test_chip_hold_validation_and_pruning_on_withdrawal() -> None:
    from chip_tournament import hold_player, resume_player, withdraw_player

    state = start_tournament(["A", "B", "C", "D"], [2] * 4, 1)
    waiting_player = state.rounds[0].matches[1].players[0]
    held = hold_player(state, waiting_player)
    with pytest.raises(ValueError, match="already on hold"):
        hold_player(held, waiting_player)
    with pytest.raises(ValueError, match="currently on hold"):
        resume_player(state, waiting_player)
    with pytest.raises(ValueError, match="cannot occupy a table"):
        bad_matches = (
            held.rounds[0].matches[0],
            replace(held.rounds[0].matches[1], table_number=2),
        )
        validate_tournament(
            replace(
                held,
                table_count=2,
                rounds=(replace(held.rounds[0], matches=bad_matches),),
            )
        )
    withdrawn = withdraw_player(held, waiting_player)
    assert withdrawn.players[waiting_player].on_hold is False
    assert withdrawn.players[waiting_player].withdrawn_round == 1
