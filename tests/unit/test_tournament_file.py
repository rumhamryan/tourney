import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from bracket_preview import build_preview
from chip_tournament import start_tournament
from table_scheduler import schedule_tables
from tournament_file import (
    ResultRecord,
    TournamentDocument,
    TournamentSnapshot,
    append_result,
    dumps_document,
    load_document,
    loads_document,
    save_document,
    undo_result,
)
from tournament_state import TournamentState, match_players, record_result


def bracket_document(format_: str = "Single Elimination") -> TournamentDocument:
    draw = build_preview(["Same", "Same", "李", "Dana"], format_)
    state = schedule_tables(TournamentState(draw, draw.names, 2)).state
    return TournamentDocument(state)


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination", "Chip Tournament"])
def test_withdrawal_and_subsequent_result_reload_and_undo(format_: str) -> None:
    from chip_tournament import ChipTournament
    from chip_tournament import record_result as chip_result
    from chip_tournament import withdraw_player as chip_withdraw
    from tournament_file import append_withdrawal
    from tournament_state import withdraw_player

    original = (
        TournamentDocument(start_tournament(["Same"] * 4, [3] * 4, 2))
        if format_ == "Chip Tournament"
        else bracket_document(format_)
    )
    state = original.state
    updated: TournamentSnapshot
    if isinstance(state, TournamentState):
        updated = schedule_tables(withdraw_player(state, 0)).state
    else:
        updated = chip_withdraw(state, 0)
    withdrawn = append_withdrawal(original, 0, updated)
    assert loads_document(dumps_document(withdrawn)) == withdrawn
    played: TournamentSnapshot
    winner: int | None
    if isinstance(updated, ChipTournament):
        active = next(match for match in updated.rounds[-1].matches if match.table_number)
        match_id, winner = active.identifier, active.players[0]
        played = chip_result(updated, match_id, winner)
    else:
        match_id = next(item.match_id for item in updated.progress if item.status == "in_progress")
        winner = match_players(updated, match_id)[0]
        assert winner is not None
        played = schedule_tables(record_result(updated, match_id, winner)).state
    document = append_result(withdrawn, match_id, winner, played)
    with patch("chip_tournament.shuffle", side_effect=AssertionError("redraw")):
        restored = undo_result(loads_document(dumps_document(document)))
        assert restored == withdrawn
        assert undo_result(restored) == original


def test_chip_withdrawal_new_round_is_validated_without_redrawing() -> None:
    from chip_tournament import record_result as chip_result
    from chip_tournament import withdraw_player
    from tournament_file import append_withdrawal

    state = start_tournament(["A", "B", "C", "D"], [3] * 4, 2)
    original = TournamentDocument(state)
    winner = state.rounds[0].matches[0].players[0]
    state = chip_result(state, "R1M1", winner)
    original = append_result(original, "R1M1", winner, state)
    target = state.rounds[0].matches[1].players[0]
    updated = withdraw_player(state, target)
    assert len(updated.rounds) > len(state.rounds)
    document = append_withdrawal(original, target, updated)
    with patch("chip_tournament.shuffle", side_effect=AssertionError("redraw")):
        assert loads_document(dumps_document(document)) == document


@pytest.mark.parametrize("corruption", ["player", "chips", "action", "missing_history"])
def test_corrupt_withdrawal_document_is_rejected(corruption: str) -> None:
    from chip_tournament import withdraw_player
    from tournament_file import append_withdrawal

    state = start_tournament(["A", "B"], [3, 3], 1)
    document = append_withdrawal(TournamentDocument(state), 0, withdraw_player(state, 0))
    payload = json.loads(dumps_document(document))
    if corruption == "player":
        payload["history"][0]["player_index"] = True
    elif corruption == "chips":
        payload["current"]["players"][0]["forfeited_chips"] = 1
    elif corruption == "action":
        payload["history"][0]["action"] = "unknown"
    else:
        payload["history"] = []
    with pytest.raises(ValueError):
        loads_document(json.dumps(payload))


def test_version_one_document_loads_with_result_history() -> None:
    original = bracket_document()
    assert isinstance(original.state, TournamentState)
    updated = schedule_tables(record_result(original.state, "W1", 0)).state
    document = append_result(original, "W1", 0, updated)
    payload = json.loads(dumps_document(document))
    payload["schema_version"] = 1
    for snapshot in [payload["current"], *(r["before"] for r in payload["history"])]:
        snapshot["schema_version"] = 1
        del snapshot["withdrawn"]
        del snapshot["on_hold"]
        del snapshot["hold_started_at_ms"]
    for record in payload["history"]:
        del record["action"]
    assert loads_document(json.dumps(payload)) == document


def test_version_two_document_loads_and_rejects_hold_action() -> None:
    from tournament_file import append_withdrawal
    from tournament_state import withdraw_player

    original = bracket_document()
    assert isinstance(original.state, TournamentState)
    updated = schedule_tables(withdraw_player(original.state, 0)).state
    document = append_withdrawal(original, 0, updated)
    payload = json.loads(dumps_document(document))
    payload["schema_version"] = 2
    for snapshot in [payload["current"], *(r["before"] for r in payload["history"])]:
        snapshot["schema_version"] = 2
        del snapshot["on_hold"]
        del snapshot["hold_started_at_ms"]
    assert loads_document(json.dumps(payload)) == document
    payload["history"][0]["action"] = "hold"
    with pytest.raises(ValueError, match="Unknown history action"):
        loads_document(json.dumps(payload))


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination", "Chip Tournament"])
def test_hold_and_resume_reload_and_undo_across_formats(format_: str) -> None:
    from chip_tournament import hold_player as chip_hold
    from chip_tournament import resume_player as chip_resume
    from tournament_file import append_hold
    from tournament_state import hold_player, resume_player

    if format_ == "Chip Tournament":
        chip_start = start_tournament(["A", "B", "C", "D"], [3] * 4, 1)
        original = TournamentDocument(chip_start)
        target = chip_start.rounds[0].matches[0].players[0]
        held_state: TournamentSnapshot = chip_hold(chip_start, target)
    else:
        draw = build_preview(["A", "B", "C", "D"], format_)
        start = schedule_tables(TournamentState(draw, draw.names, 1)).state
        original = TournamentDocument(start)
        active = next(item for item in start.progress if item.status == "in_progress")
        player = match_players(start, active.match_id)[0]
        assert player is not None
        target = player
        held_state = schedule_tables(hold_player(start, target)).state
    held = append_hold(original, target, True, held_state)
    assert loads_document(dumps_document(held)) == held

    if isinstance(held_state, TournamentState):
        resumed_state: TournamentSnapshot = schedule_tables(resume_player(held_state, target)).state
    else:
        resumed_state = chip_resume(held_state, target)
    resumed = append_hold(held, target, False, resumed_state)
    with patch("chip_tournament.shuffle", side_effect=AssertionError("redraw")):
        reloaded = loads_document(dumps_document(resumed))
        assert reloaded == resumed
        assert undo_result(reloaded) == held
        assert undo_result(undo_result(reloaded)) == original


def test_corrupt_hold_document_is_rejected() -> None:
    from chip_tournament import hold_player
    from tournament_file import append_hold

    state = start_tournament(["A", "B", "C", "D"], [3] * 4, 1)
    target = state.rounds[0].matches[0].players[0]
    document = append_hold(TournamentDocument(state), target, True, hold_player(state, target))
    payload = json.loads(dumps_document(document))
    payload["history"] = []
    with pytest.raises(ValueError):
        loads_document(json.dumps(payload))


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination"])
def test_all_results_undo_exactly_after_reload(format_: str) -> None:
    document = bracket_document(format_)
    checkpoints = []
    while True:
        state = document.state
        assert isinstance(state, TournamentState)
        active = next((item for item in state.progress if item.status == "in_progress"), None)
        if active is None:
            break
        checkpoints.append(document)
        players = match_players(state, active.match_id)
        winner = players[1] if active.match_id == "GF" else players[0]
        assert winner is not None
        updated = schedule_tables(record_result(state, active.match_id, winner)).state
        document = append_result(document, active.match_id, winner, updated)
        document = loads_document(dumps_document(document))
    assert checkpoints
    if format_ == "Double Elimination":
        assert isinstance(document.history[-1], ResultRecord)
        assert document.history[-1].match_id == "RESET"
    for checkpoint in reversed(checkpoints):
        document = undo_result(document)
        assert document == checkpoint
    with pytest.raises(ValueError, match="No result"):
        undo_result(document)


def test_chip_rounds_counts_byes_and_tables_restore_without_randomness() -> None:
    from chip_tournament import record_result as record_chip_result

    document = TournamentDocument(start_tournament(["Same"] * 5, [2] * 5, 1))
    checkpoints = []
    for _ in range(5):
        state = document.state
        assert not isinstance(state, TournamentState)
        match = next(match for match in state.rounds[-1].matches if match.table_number)
        checkpoints.append(document)
        updated = record_chip_result(state, match.identifier, match.players[0])
        document = append_result(document, match.identifier, match.players[0], updated)
    with patch("chip_tournament.shuffle", side_effect=AssertionError("redraw")):
        document = loads_document(dumps_document(document))
        for checkpoint in reversed(checkpoints):
            document = undo_result(document)
            assert document == checkpoint


def test_undo_then_correct_replaces_history_continuation() -> None:
    original = bracket_document()
    assert isinstance(original.state, TournamentState)
    first = schedule_tables(record_result(original.state, "W1", 0)).state
    document = append_result(original, "W1", 0, first)
    restored = undo_result(document)
    assert isinstance(restored.state, TournamentState)
    corrected = schedule_tables(record_result(restored.state, "W1", 1)).state
    document = append_result(restored, "W1", 1, corrected)
    assert len(document.history) == 1
    assert isinstance(document.history[0], ResultRecord)
    assert document.history[0].winner_index == 1
    assert undo_result(document) == original


def test_failed_atomic_save_keeps_previous_document(tmp_path: Path) -> None:
    path = tmp_path / "比赛.json"
    original = bracket_document()
    save_document(path, original)
    with (
        patch("tournament_storage.os.replace", side_effect=OSError("disk full")),
        pytest.raises(OSError),
    ):
        save_document(path, original)
    assert load_document(path) == original
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("corruption", ["winner", "identity", "transition", "version"])
def test_corrupt_history_is_rejected(corruption: str) -> None:
    document = bracket_document()
    assert isinstance(document.state, TournamentState)
    updated = schedule_tables(record_result(document.state, "W1", 0)).state
    payload = json.loads(dumps_document(append_result(document, "W1", 0, updated)))
    if corruption == "winner":
        payload["history"][0]["winner_index"] = True
    elif corruption == "identity":
        payload["history"][0]["before"]["table_count"] = 3
    elif corruption == "transition":
        payload["current"] = payload["history"][0]["before"]
    else:
        payload["schema_version"] = 99
    with pytest.raises(ValueError):
        loads_document(json.dumps(payload))


def test_completed_snapshot_cannot_claim_empty_history() -> None:
    original = bracket_document()
    assert isinstance(original.state, TournamentState)
    completed = record_result(original.state, "W1", 0)
    with pytest.raises(ValueError):
        dumps_document(replace(original, state=completed))
