"""Versioned chip snapshots, retaining random draws and their full result history."""

import json
from dataclasses import asdict
from pathlib import Path

from chip_tournament import ChipMatch, ChipPlayer, ChipRound, ChipTournament, validate_tournament
from tournament_storage import (
    _boolean,
    _integer,
    _invalid_constant,
    _list,
    _object,
    _optional_integer,
    _save_contents,
    _string,
    _unique_object,
)

_V2_SCHEMA_VERSION = 2
_SCHEMA_VERSION = 3
_MATCH_PLAYERS = 2


def _player(value: object) -> ChipPlayer:
    if isinstance(value, dict):
        value = {"hold_started_at_ms": None, **value}
    item = _object(
        value,
        {
            "name",
            "starting_chips",
            "chips",
            "byes",
            "withdrawn_round",
            "forfeited_chips",
            "on_hold",
            "hold_started_at_ms",
        },
    )
    return ChipPlayer(
        _string(item["name"]),
        _integer(item["starting_chips"]),
        _integer(item["chips"]),
        _integer(item["byes"]),
        _optional_integer(item["withdrawn_round"]),
        _integer(item["forfeited_chips"]),
        _boolean(item["on_hold"]),
        _optional_integer(item["hold_started_at_ms"]),
    )


def _match(value: object) -> ChipMatch:
    if isinstance(value, dict):
        value = {"started_at_ms": None, "finished_at_ms": None, **value}
    item = _object(
        value,
        {
            "identifier",
            "players",
            "table_number",
            "winner_index",
            "disposition",
            "started_at_ms",
            "finished_at_ms",
        },
    )
    players = _list(item["players"])
    if len(players) != _MATCH_PLAYERS:
        raise ValueError("Each matchup must contain two players.")
    return ChipMatch(
        _string(item["identifier"]),
        (_integer(players[0]), _integer(players[1])),
        _optional_integer(item["table_number"]),
        _optional_integer(item["winner_index"]),
        _string(item["disposition"]),
        _optional_integer(item["started_at_ms"]),
        _optional_integer(item["finished_at_ms"]),
    )


def _round(value: object) -> ChipRound:
    item = _object(value, {"number", "matches", "bye_index"})
    return ChipRound(
        _integer(item["number"]),
        tuple(_match(match) for match in _list(item["matches"])),
        _optional_integer(item["bye_index"]),
    )


def dumps_tournament(state: ChipTournament) -> str:
    """Serialize a complete validated chip tournament in readable Unicode JSON."""
    validate_tournament(state)
    payload = {"schema_version": _SCHEMA_VERSION, "format": "Chip Tournament", **asdict(state)}
    return json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def loads_tournament(contents: str) -> ChipTournament:
    """Restore chip counts, rounds, byes, and tables without redrawing the round."""
    try:
        value = json.loads(
            contents, object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("This is not a valid tournament JSON file.") from error
    item = _object(value, {"schema_version", "format", "players", "table_count", "rounds"})
    version = _integer(item["schema_version"])
    if version not in {1, _V2_SCHEMA_VERSION, _SCHEMA_VERSION} or (
        item["format"] != "Chip Tournament"
    ):
        raise ValueError("Unsupported chip tournament file version or format.")
    if version == 1:
        item = _upgrade_legacy(item)
    elif version == _V2_SCHEMA_VERSION:
        item = _upgrade_v2(item)
    state = ChipTournament(
        tuple(_player(player) for player in _list(item["players"])),
        _integer(item["table_count"]),
        tuple(_round(round_) for round_ in _list(item["rounds"])),
    )
    validate_tournament(state)
    return state


def _upgrade_v2(item: dict[str, object]) -> dict[str, object]:
    for value in _list(item["players"]):
        player = _object(
            value,
            {"name", "starting_chips", "chips", "byes", "withdrawn_round", "forfeited_chips"},
        )
        player.update(on_hold=False, hold_started_at_ms=None)
    return item


def _upgrade_legacy(item: dict[str, object]) -> dict[str, object]:
    for value in _list(item["players"]):
        player = _object(value, {"name", "starting_chips", "chips", "byes"})
        player.update(
            withdrawn_round=None, forfeited_chips=0, on_hold=False, hold_started_at_ms=None
        )
    for value in _list(item["rounds"]):
        round_ = _object(value, {"number", "matches", "bye_index"})
        for match_value in _list(round_["matches"]):
            if isinstance(match_value, dict):
                match_value.setdefault("started_at_ms", None)
                match_value.setdefault("finished_at_ms", None)
            match = _object(
                match_value,
                {
                    "identifier",
                    "players",
                    "table_number",
                    "winner_index",
                    "started_at_ms",
                    "finished_at_ms",
                },
            )
            match["disposition"] = "played"
    return item


def save_tournament(path: Path, state: ChipTournament) -> None:
    """Atomically save a chip snapshot; a failed write leaves the old file intact."""
    _save_contents(path, dumps_tournament(state))


def load_tournament(path: Path) -> ChipTournament:
    """Read and validate a chip snapshot without changing application state."""
    return loads_tournament(path.read_text(encoding="utf-8"))
