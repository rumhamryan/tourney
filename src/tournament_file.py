"""Atomic tournament documents with validated, persistent result checkpoints."""

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import chip_storage
import tournament_storage
from chip_tournament import (
    ChipTournament,
    _dispatch,
    _hold_state,
    _prune_holds,
    _resume_state,
    _withdrawal_state,
)
from chip_tournament import tournament_finished as chip_finished
from chip_tournament import validate_tournament as validate_chip
from tournament_state import TournamentState, ready_matches, record_result, validate_tournament
from tournament_state import hold_player as hold_bracket_player
from tournament_state import resume_player as resume_bracket_player
from tournament_state import withdraw_player as withdraw_bracket_player
from tournament_storage import (
    _integer,
    _invalid_constant,
    _list,
    _object,
    _save_contents,
    _string,
    _unique_object,
)

TournamentSnapshot = TournamentState | ChipTournament
_DOCUMENT_TYPE = "tourney-history"
_V2_SCHEMA_VERSION = 2
_SCHEMA_VERSION = 3


@dataclass(frozen=True)
class ResultRecord:
    """One winner selection and the exact physical assignments before it."""

    match_id: str
    winner_index: int
    before: TournamentSnapshot


@dataclass(frozen=True)
class WithdrawalRecord:
    """One withdrawal, including all automatic consequences, as an undo checkpoint."""

    player_index: int
    before: TournamentSnapshot


@dataclass(frozen=True)
class HoldRecord:
    """One hold or resume action, including any automatic table dispatch."""

    player_index: int
    on_hold: bool
    before: TournamentSnapshot


HistoryRecord = ResultRecord | WithdrawalRecord | HoldRecord


@dataclass(frozen=True)
class TournamentDocument:
    """Current play and its remaining undo stack, oldest checkpoint first."""

    state: TournamentSnapshot
    history: tuple[HistoryRecord, ...] = ()


def _snapshot_payload(state: TournamentSnapshot) -> dict[str, Any]:
    contents = (
        tournament_storage.dumps_tournament(state)
        if isinstance(state, TournamentState)
        else chip_storage.dumps_tournament(state)
    )
    payload: dict[str, Any] = json.loads(contents)
    return payload


def _snapshot(value: object) -> TournamentSnapshot:
    if not isinstance(value, dict):
        raise ValueError("Expected a tournament snapshot.")
    contents = json.dumps(value, allow_nan=False)
    if value.get("format") == "Chip Tournament":
        return chip_storage.loads_tournament(contents)
    return tournament_storage.loads_tournament(contents)


def _validate_bracket_transition(
    record: ResultRecord, before: TournamentState, after: TournamentState
) -> None:
    expected = record_result(before, record.match_id, record.winner_index)
    _validate_bracket_assignments(expected, after)


def _validate_bracket_assignments(expected: TournamentState, after: TournamentState) -> None:
    if replace(after, progress=expected.progress) != expected:
        raise ValueError("History changes the tournament identity.")
    previous = {item.match_id: item for item in expected.progress}
    current = {item.match_id: item for item in after.progress}
    if any(current.get(identifier) != item for identifier, item in previous.items()):
        raise ValueError("History changes an unrelated result or table assignment.")
    assigned = [item for identifier, item in current.items() if identifier not in previous]
    eligible = {match.identifier for match in ready_matches(expected)}
    if any(item.status != "in_progress" or item.match_id not in eligible for item in assigned):
        raise ValueError("History contains an invalid automatic assignment.")
    free = expected.table_count - sum(item.status == "in_progress" for item in expected.progress)
    if len(assigned) != min(free, len(eligible)):
        raise ValueError("History does not include the automatic table assignments.")


def _chip_result(record: ResultRecord, before: ChipTournament) -> ChipTournament:
    round_ = before.rounds[-1]
    match = next((match for match in round_.matches if match.identifier == record.match_id), None)
    if match is None or match.table_number is None or match.winner_index is not None:
        raise ValueError("History must record an active match.")
    if type(record.winner_index) is not int or record.winner_index not in match.players:
        raise ValueError("History contains an invalid winner.")
    loser = next(player for player in match.players if player != record.winner_index)
    players = tuple(
        replace(player, chips=player.chips - 1) if index == loser else player
        for index, player in enumerate(before.players)
    )
    completed = replace(match, winner_index=record.winner_index, table_number=None)
    round_ = replace(
        round_, matches=tuple(completed if item == match else item for item in round_.matches)
    )
    return _prune_holds(replace(before, players=players, rounds=(*before.rounds[:-1], round_)))


def _validate_chip_transition(
    record: ResultRecord, before: ChipTournament, after: ChipTournament
) -> None:
    expected = _chip_result(record, before)
    _validate_chip_after(expected, before, after)


def _validate_chip_after(
    expected: ChipTournament, before: ChipTournament, after: ChipTournament
) -> None:
    new_round = not chip_finished(expected) and all(
        match.winner_index is not None for match in expected.rounds[-1].matches
    )
    if not new_round:
        if after != _dispatch(expected):
            raise ValueError("History changes unrelated chip play.")
        return
    if len(after.rounds) != len(expected.rounds) + 1 or after.rounds[:-1] != expected.rounds:
        raise ValueError("History must retain completed rounds and add exactly one round.")
    bye = after.rounds[-1].bye_index
    players = tuple(
        replace(player, byes=player.byes + 1) if index == bye else player
        for index, player in enumerate(expected.players)
    )
    if after.players != players or after.table_count != before.table_count:
        raise ValueError("History changes chip counts or tournament identity.")
    if any(match.winner_index is not None for match in after.rounds[-1].matches):
        raise ValueError("A generated round cannot already contain results.")
    unassigned = replace(
        after,
        rounds=(
            *after.rounds[:-1],
            replace(
                after.rounds[-1],
                matches=tuple(
                    replace(match, table_number=None) for match in after.rounds[-1].matches
                ),
            ),
        ),
    )
    if after != _dispatch(unassigned):
        raise ValueError("History contains invalid chip table assignments.")


def _validate_transition(record: HistoryRecord, after: TournamentSnapshot) -> None:
    if isinstance(record, WithdrawalRecord):
        _validate_withdrawal_transition(record, after)
        return
    if isinstance(record, HoldRecord):
        _validate_hold_transition(record, after)
        return
    if isinstance(record.before, TournamentState) and isinstance(after, TournamentState):
        _validate_bracket_transition(record, record.before, after)
    elif isinstance(record.before, ChipTournament) and isinstance(after, ChipTournament):
        _validate_chip_transition(record, record.before, after)
    else:
        raise ValueError("History cannot change tournament formats.")


def _validate_hold_transition(record: HoldRecord, after: TournamentSnapshot) -> None:
    before = record.before
    if isinstance(before, TournamentState) and isinstance(after, TournamentState):
        expected = (
            hold_bracket_player(before, record.player_index)
            if record.on_hold
            else resume_bracket_player(before, record.player_index)
        )
        _validate_bracket_assignments(expected, after)
    elif isinstance(before, ChipTournament) and isinstance(after, ChipTournament):
        chip_expected = (
            _hold_state(before, record.player_index)
            if record.on_hold
            else _resume_state(before, record.player_index)
        )
        _validate_chip_after(chip_expected, before, after)
    else:
        raise ValueError("History cannot change tournament formats.")


def _validate_withdrawal_transition(record: WithdrawalRecord, after: TournamentSnapshot) -> None:
    before = record.before
    if isinstance(before, TournamentState) and isinstance(after, TournamentState):
        _validate_bracket_assignments(withdraw_bracket_player(before, record.player_index), after)
    elif isinstance(before, ChipTournament) and isinstance(after, ChipTournament):
        _validate_chip_after(_withdrawal_state(before, record.player_index), before, after)
    else:
        raise ValueError("History cannot change tournament formats.")


def validate_document(document: TournamentDocument) -> None:
    """Check every snapshot and result transition without scheduling or random draws."""
    snapshots = (*[record.before for record in document.history], document.state)
    for state in snapshots:
        if isinstance(state, TournamentState):
            validate_tournament(state)
        else:
            validate_chip(state)
    initial = snapshots[0]
    if isinstance(initial, TournamentState):
        completed = (
            bool(initial.withdrawn)
            or bool(initial.on_hold)
            or any(
                item.status in {"completed", "forfeit", "no_contest"} for item in initial.progress
            )
        )
    else:
        completed = (
            any(p.withdrawn_round is not None or p.on_hold for p in initial.players)
            or len(initial.rounds) != 1
            or any(match.winner_index is not None for match in initial.rounds[0].matches)
        )
    if completed:
        raise ValueError("A tournament document must retain history for every result.")
    for record, after in zip(document.history, snapshots[1:], strict=True):
        _validate_transition(record, after)


def append_result(
    document: TournamentDocument, match_id: str, winner_index: int, updated: TournamentSnapshot
) -> TournamentDocument:
    """Append a checkpoint after result recording and automatic dispatch have succeeded."""
    candidate = TournamentDocument(
        updated, (*document.history, ResultRecord(match_id, winner_index, document.state))
    )
    validate_document(candidate)
    return candidate


def undo_result(document: TournamentDocument) -> TournamentDocument:
    """Restore the latest checkpoint, including its original table assignments."""
    validate_document(document)
    if not document.history:
        raise ValueError("No result is available to undo.")
    return TournamentDocument(document.history[-1].before, document.history[:-1])


def append_withdrawal(
    document: TournamentDocument, player_index: int, updated: TournamentSnapshot
) -> TournamentDocument:
    """Append and validate one withdrawal and its automatic scheduling effects."""
    candidate = TournamentDocument(
        updated, (*document.history, WithdrawalRecord(player_index, document.state))
    )
    validate_document(candidate)
    return candidate


def append_hold(
    document: TournamentDocument,
    player_index: int,
    on_hold: bool,
    updated: TournamentSnapshot,
) -> TournamentDocument:
    """Append and validate one hold or resume action and its automatic dispatch."""
    candidate = TournamentDocument(
        updated, (*document.history, HoldRecord(player_index, on_hold, document.state))
    )
    validate_document(candidate)
    return candidate


def _record_payload(record: HistoryRecord) -> dict[str, Any]:
    if isinstance(record, WithdrawalRecord):
        return {
            "action": "withdrawal",
            "player_index": record.player_index,
            "before": _snapshot_payload(record.before),
        }
    if isinstance(record, HoldRecord):
        return {
            "action": "hold" if record.on_hold else "resume",
            "player_index": record.player_index,
            "before": _snapshot_payload(record.before),
        }
    return {
        "action": "result",
        "match_id": record.match_id,
        "winner_index": record.winner_index,
        "before": _snapshot_payload(record.before),
    }


def dumps_document(document: TournamentDocument) -> str:
    """Encode the complete current tournament and persistent undo stack."""
    validate_document(document)
    payload = {
        "document_type": _DOCUMENT_TYPE,
        "schema_version": _SCHEMA_VERSION,
        "current": _snapshot_payload(document.state),
        "history": [_record_payload(record) for record in document.history],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _record(value: object) -> HistoryRecord:
    if isinstance(value, dict) and value.get("action") == "withdrawal":
        item = _object(value, {"action", "player_index", "before"})
        return WithdrawalRecord(_integer(item["player_index"]), _snapshot(item["before"]))
    if isinstance(value, dict) and value.get("action") in {"hold", "resume"}:
        item = _object(value, {"action", "player_index", "before"})
        return HoldRecord(
            _integer(item["player_index"]),
            item["action"] == "hold",
            _snapshot(item["before"]),
        )
    if isinstance(value, dict) and value.get("action") == "result":
        value = {key: item for key, item in value.items() if key != "action"}
    item = _object(value, {"match_id", "winner_index", "before"})
    return ResultRecord(
        _string(item["match_id"]), _integer(item["winner_index"]), _snapshot(item["before"])
    )


def _decode(contents: str) -> Any:
    try:
        return json.loads(
            contents, object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("This is not a valid tournament JSON file.") from error


def _validate_history_version(version: int, entries: list[Any]) -> None:
    allowed = (
        {"result", "withdrawal"}
        if version == _V2_SCHEMA_VERSION
        else {"result", "withdrawal", "hold", "resume"}
    )
    for value in entries:
        if version == 1:
            _object(value, {"match_id", "winner_index", "before"})
        elif not isinstance(value, dict) or value.get("action") not in allowed:
            raise ValueError("Unknown history action.")


def loads_document(contents: str) -> TournamentDocument:
    """Load a history document, rejecting unsupported versions and corrupt checkpoints."""
    item = _object(_decode(contents), {"document_type", "schema_version", "current", "history"})
    version = _integer(item["schema_version"])
    if item["document_type"] != _DOCUMENT_TYPE or version not in {
        1,
        _V2_SCHEMA_VERSION,
        _SCHEMA_VERSION,
    }:
        raise ValueError("Unsupported tournament document version or type.")
    entries = _list(item["history"])
    _validate_history_version(version, entries)
    document = TournamentDocument(
        _snapshot(item["current"]), tuple(_record(value) for value in entries)
    )
    validate_document(document)
    return document


def load_document(path: Path) -> TournamentDocument:
    """Read a tournament file with its full undo history."""
    return loads_document(path.read_text(encoding="utf-8"))


def read_tournament_file(path: Path) -> TournamentDocument | TournamentSnapshot:
    """Read new documents or legacy snapshots; legacy snapshots are for viewing only."""
    contents = path.read_text(encoding="utf-8")
    value = _decode(contents)
    if isinstance(value, dict) and "document_type" in value:
        return loads_document(contents)
    return _snapshot(value)


def save_document(path: Path, document: TournamentDocument) -> None:
    """Atomically save; a failed write preserves the previous tournament file."""
    _save_contents(path, dumps_document(document))
