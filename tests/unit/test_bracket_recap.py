from bracket_preview import build_preview
from bracket_recap import build_recap
from tournament_state import MatchProgress, TournamentState, validate_tournament


def test_single_recap_counts_played_matches_and_keeps_timing() -> None:
    draw = build_preview(["A", "B", "C", "D"], "Single Elimination")
    state = TournamentState(
        draw,
        draw.names,
        2,
        draw_locked=True,
        progress=(
            MatchProgress("W1", "completed", 0, started_at_ms=0, finished_at_ms=60_000),
            MatchProgress("W2", "completed", 2),
            MatchProgress("W3", "completed", 0, started_at_ms=0, finished_at_ms=120_000),
        ),
    )
    validate_tournament(state)
    recap = build_recap(state)
    assert recap.wins == (2, 0, 1, 0)
    assert recap.losses == (0, 1, 1, 1)
    assert recap.streaks == (2, 0, 1, 0)
    assert [match.duration for match in recap.matches] == [60_000, None, 120_000]


def test_single_recap_excludes_byes_and_forfeits_from_records() -> None:
    draw = build_preview(["A", "B", "C"], "Single Elimination")
    state = TournamentState(
        draw,
        draw.names,
        1,
        draw_locked=True,
        withdrawn=(1,),
        progress=(
            MatchProgress("W1", "forfeit", 0),
            MatchProgress("W3", "completed", 2),
        ),
    )
    validate_tournament(state)
    recap = build_recap(state)
    assert recap.wins == (0, 0, 1)
    assert recap.losses == (1, 0, 0)
    assert recap.streaks == (0, 0, 1)
    assert [match.status for match in recap.matches] == ["forfeit", "bye", "completed"]
    assert all(match.duration is None for match in recap.matches)
