from unittest.mock import patch

import pytest

from bracket_preview import build_preview
from bracket_recap import build_recap
from chip_tournament import record_result, start_tournament, withdraw_player
from recap_podium import podium_places
from tournament_state import MatchProgress, TournamentState


def test_single_podium_keeps_semifinal_losers_joint_third() -> None:
    draw = build_preview(["A", "B", "C", "D"], "Single Elimination")
    state = TournamentState(
        draw,
        draw.names,
        2,
        draw_locked=True,
        progress=(
            MatchProgress("W1", "completed", 0),
            MatchProgress("W2", "completed", 2),
            MatchProgress("W3", "completed", 0),
        ),
    )
    assert podium_places(state) == (("A",), ("C",), ("B", "D"))


def test_chip_podium_uses_elimination_round_with_joint_third() -> None:
    with patch("chip_tournament.shuffle"):
        state = start_tournament(["A", "B", "C", "D"], [1] * 4, 2)
        state = record_result(state, "R1M1", 0)
        state = record_result(state, "R1M2", 2)
        state = record_result(state, "R2M1", 0)
    assert podium_places(state) == (("A",), ("C",), ("B", "D"))


def test_two_player_podium_does_not_invent_third_place() -> None:
    with patch("chip_tournament.shuffle"):
        state = start_tournament(["A", "B"], [1, 1], 1)
        state = record_result(state, "R1M1", 0)
    assert podium_places(state) == (("A",), ("B",), ())


def test_withdrawn_players_do_not_appear_on_podium() -> None:
    with patch("chip_tournament.shuffle"):
        state = start_tournament(["A", "B"], [1, 1], 1)
        state = withdraw_player(state, 1)
    assert podium_places(state) == (("A",), (), ())


@pytest.mark.parametrize(
    "finals,places",
    [
        ([("GF", 0)], (("A",), ("B",), ("C",))),
        ([("GF", 1), ("RESET", 0)], (("A",), ("B",), ("C",))),
        ([("GF", 1), ("RESET", 1)], (("B",), ("A",), ("C",))),
    ],
)
def test_double_podium_uses_elimination_not_first_losses(
    finals: list[tuple[str, int]],
    places: tuple[tuple[str, ...], ...],
) -> None:
    draw = build_preview(["A", "B", "C", "D"], "Double Elimination")
    results = [("W1", 0), ("W2", 2), ("W3", 0), ("L1", 1), ("L2", 1), *finals]
    state = TournamentState(
        draw,
        draw.names,
        2,
        draw_locked=True,
        progress=tuple(
            MatchProgress(identifier, "completed", winner) for identifier, winner in results
        ),
    )
    assert podium_places(state) == places
    recap = build_recap(state)
    assert [match.identifier for match in recap.matches] == [
        identifier for identifier, _ in results
    ]
    assert sum(recap.wins) == len(results)
    assert sum(recap.losses) == len(results)
