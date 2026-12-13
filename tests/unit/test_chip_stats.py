from dataclasses import replace
from unittest.mock import patch

from chip_stats import build_recap
from chip_tournament import record_result, start_tournament, withdraw_player

_MINUTE_MS = 60_000
_THREE_MATCHES = 3
_TWO_MATCHES = 2


def test_recap_tracks_streaks_path_and_duration_ties() -> None:
    with patch("chip_tournament.shuffle"):
        state = start_tournament(["A", "B"], [2, 2], 1)
        state = record_result(state, "R1M1", 0)
        state = record_result(state, "R2M1", 1)
        state = record_result(state, "R3M1", 0)
    rounds = tuple(
        replace(
            round_, matches=(replace(round_.matches[0], started_at_ms=0, finished_at_ms=duration),)
        )
        for round_, duration in zip(state.rounds, [60_000, 120_000, 60_000], strict=True)
    )
    recap = build_recap(replace(state, rounds=rounds))
    assert recap.played == _THREE_MATCHES
    assert recap.wins == (2, 1)
    assert recap.losses == (1, 2)
    assert recap.streaks == (1, 1)
    assert recap.median_ms == _MINUTE_MS
    assert len(recap.shortest) == _TWO_MATCHES
    assert recap.longest[0].identifier == "R2M1"
    assert [match.winner_index for match in recap.path] == [0, 1, 0]


def test_forfeits_do_not_inflate_records_streaks_or_timing() -> None:
    with patch("chip_tournament.shuffle"):
        state = start_tournament(["Same", "Same"], [2, 2], 1)
        state = record_result(state, "R1M1", 0)
        state = withdraw_player(state, 1)
    recap = build_recap(state)
    assert recap.played == 1
    assert recap.forfeits == 1
    assert recap.wins == (1, 0)
    assert recap.losses == (0, 1)
    assert recap.streaks == (1, 0)
    assert len(recap.path) == _TWO_MATCHES


def test_legacy_untimed_matches_are_unavailable() -> None:
    with patch("chip_tournament.shuffle"):
        state = start_tournament(["A", "B"], [1, 1], 1)
        state = record_result(state, "R1M1", 0)
    match = replace(state.rounds[0].matches[0], started_at_ms=None, finished_at_ms=None)
    state = replace(state, rounds=(replace(state.rounds[0], matches=(match,)),))
    recap = build_recap(state)
    assert recap.median_ms is None
    assert recap.shortest == recap.longest == ()


def test_byes_preserve_a_streak_without_adding_a_win() -> None:
    with patch("chip_tournament.shuffle"), patch("chip_tournament.choice", return_value=0):
        state = start_tournament(["A", "B", "C"], [1, 1, 1], 1)
        state = record_result(state, "R1M1", 1)
        state = record_result(state, "R2M1", 0)
    recap = build_recap(state)
    assert recap.wins == (1, 1, 0)
    assert recap.streaks == (1, 1, 0)
    assert [match.identifier for match in recap.path] == ["R2M1"]


def test_uninterrupted_wins_accumulate_and_even_median_is_averaged() -> None:
    with patch("chip_tournament.shuffle"):
        state = start_tournament(["A", "B"], [2, 2], 1)
        state = record_result(state, "R1M1", 0)
        state = record_result(state, "R2M1", 0)
    rounds = tuple(
        replace(
            round_, matches=(replace(round_.matches[0], started_at_ms=0, finished_at_ms=duration),)
        )
        for round_, duration in zip(state.rounds, [60_000, 120_000], strict=True)
    )
    recap = build_recap(replace(state, rounds=rounds))
    assert recap.streaks == (2, 0)
    assert recap.median_ms == _MINUTE_MS * 1.5
