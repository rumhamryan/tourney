from collections.abc import Iterator
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest
from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QSplitter, QTextEdit, QTreeWidget

from bracket_preview import build_preview
from bracket_view import BracketView
from chip_tournament import record_result as record_chip_result
from chip_tournament import start_tournament as start_chip_tournament
from chip_tournament import withdraw_player as withdraw_chip_player
from chip_view import ChipView
from main_menu import MainMenu, _PlayersDialog
from recap_podium import RecapContent
from tournament_file import ResultRecord, load_document
from tournament_state import MatchProgress, TournamentState
from tournament_storage import save_tournament


@pytest.fixture
def window(monkeypatch: pytest.MonkeyPatch) -> Iterator[MainMenu]:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    application = QApplication.instance() or QApplication([])
    assert isinstance(application, QApplication)
    menu = MainMenu()
    menu.show()
    yield menu
    menu.close()
    for _ in range(500):
        application.processEvents()
        if not menu._scheduling_threads:
            break
        QTest.qWait(10)
    menu.deleteLater()
    application.processEvents()


def wait(menu: MainMenu) -> None:
    for _ in range(500):
        QApplication.processEvents()
        if not menu.bracket_view.scheduling:
            return
        QTest.qWait(10)
    pytest.fail("Scheduling did not finish")


def start(menu: MainMenu, path: Path, format_: str = "Single Elimination") -> None:
    with (
        patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(path), "")),
        patch("main_menu.shuffle_names", side_effect=lambda names: names),
    ):
        menu._show_preview(format_, ["A", "B", "C", "D"], 2)
    wait(menu)


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination", "Chip Tournament"])
def test_players_dialog_withdraw_reload_and_undo(
    window: MainMenu, tmp_path: Path, format_: str
) -> None:
    path = tmp_path / "withdrawal.json"
    if format_ == "Chip Tournament":
        window.player_entry.restore_chip_setup(["A", "B", "C", "D"], [3] * 4, 2)
    start(window, path, format_)
    original = window.document

    def choose() -> None:
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, _PlayersDialog)
        item = dialog.roster.topLevelItem(0)
        assert item is not None
        dialog.roster.setCurrentItem(item)
        assert dialog.withdraw_button.isEnabled()
        dialog.withdraw_button.click()

    QTimer.singleShot(0, choose)
    with patch(
        "main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes
    ) as confirm:
        window._show_players()
    wait(window)
    assert confirm.call_args.kwargs["confirm_label"] == "Withdraw A"
    assert load_document(path) == window.document
    with patch("main_menu.QFileDialog.getOpenFileName", return_value=(str(path), "")):
        window._load_tournament()
    assert "withdrawal" in window._undo_description()
    if format_ == "Chip Tournament":
        assert window.chip_tournament is not None
        assert window.chip_tournament.players[0].chips == 0
        last = window.chip_view.leaderboard.topLevelItem(3)
        assert last is not None and "Withdrawn" in last.text(0)
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes):
        window._undo_result()
    assert window.document == original


def test_withdrawal_cancel_and_save_failure_preserve_committed_tournament(
    window: MainMenu, tmp_path: Path
) -> None:
    path = tmp_path / "withdrawal.json"
    start(window, path)
    original = window.document
    contents = path.read_bytes()
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.No):
        window._withdraw_player(0)
    assert window.document == original
    assert path.read_bytes() == contents
    with (
        patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes),
        patch("main_menu.save_document", side_effect=OSError("disk full")),
        patch("main_menu.MainMenu._show_warning") as warning,
    ):
        window._withdraw_player(0)
    warning.assert_called_once()
    assert window.document == original
    assert path.read_bytes() == contents
    assert window.bracket_view.players_button.isEnabled()


def test_players_dialog_distinguishes_duplicate_names_and_ineligible_players(
    window: MainMenu,
) -> None:
    from chip_tournament import start_tournament, withdraw_player

    state = withdraw_player(start_tournament(["Same"] * 4, [3] * 4, 2), 0)
    dialog = _PlayersDialog(state, window)
    first, second = dialog.roster.topLevelItem(0), dialog.roster.topLevelItem(1)
    assert first is not None and second is not None
    assert first.text(0) != second.text(0)
    assert "Withdrawn" in first.text(1)
    dialog.roster.setCurrentItem(first)
    assert not dialog.withdraw_button.isEnabled()
    dialog.roster.setCurrentItem(second)
    assert dialog.withdraw_button.isEnabled()
    dialog.deleteLater()


def test_withdrawal_confirmation_uses_named_action_and_cancel(window: MainMenu) -> None:
    def cancel() -> None:
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QMessageBox)
        confirm = dialog.button(QMessageBox.StandardButton.Yes)
        cancel_button = dialog.button(QMessageBox.StandardButton.No)
        assert confirm is not None and cancel_button is not None
        assert confirm.text() == "Withdraw Alice"
        assert cancel_button.text() == "Cancel"
        assert dialog.defaultButton() == cancel_button
        cancel_button.click()

    QTimer.singleShot(0, cancel)
    assert (
        window._confirm_action(
            "Withdraw Alice?", "All chips will be forfeited.", confirm_label="Withdraw Alice"
        )
        == QMessageBox.StandardButton.No
    )


def test_withdrawal_schedule_failure_preserves_tournament(window: MainMenu, tmp_path: Path) -> None:
    path = tmp_path / "schedule-failure.json"
    start(window, path)
    original = window.document
    contents = path.read_bytes()
    with (
        patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes),
        patch("main_menu.schedule_tables", side_effect=RuntimeError("scheduler failed")),
        patch("main_menu.MainMenu._show_warning") as warning,
    ):
        window._withdraw_player(0)
    warning.assert_called_once()
    assert window.document == original
    assert path.read_bytes() == contents
    assert window.bracket_view.players_button.isEnabled()


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination"])
def test_reopen_and_undo_restore_tables(window: MainMenu, tmp_path: Path, format_: str) -> None:
    path = tmp_path / "tournament.json"
    start(window, path, format_)
    original = window.tournament
    window._record_result("W1", 0)
    wait(window)
    assert window._undo_description() == (
        "Do you want to return table 1 assignment from unassigned back to W1?"
    )
    window._record_result("W2", 2)
    wait(window)
    with patch("main_menu.QFileDialog.getOpenFileName", return_value=(str(path), "")):
        window._load_tournament()
    current_box = "L1" if format_ == "Double Elimination" else "unassigned"
    assert window._undo_description() == (
        f"Do you want to return table 2 assignment from {current_box} back to W2?"
    )
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes):
        window.bracket_view.undo_button.click()
        window.bracket_view.undo_button.click()
    assert window.tournament == original
    assert load_document(path).state == original
    assert not window.bracket_view.undo_button.isEnabled()


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination", "Chip Tournament"])
def test_undo_prompt_identifies_reassigned_table(
    window: MainMenu, tmp_path: Path, format_: str
) -> None:
    path = tmp_path / "tournament.json"
    names = ["A", "B", "C", "D"]
    if format_ == "Chip Tournament":
        window.player_entry.restore_chip_setup(names, [1] * 4, 1)
    with (
        patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(path), "")),
        patch("main_menu.shuffle_names", side_effect=lambda players: players),
        patch("chip_tournament.shuffle"),
    ):
        window._show_preview(format_, names, 1)
    wait(window)
    assert window.document is not None
    original = window.document.state
    if format_ == "Chip Tournament":
        window._record_chip_result("R1M1", 0)
        current_box, last_box = "R1M2", "R1M1"
    else:
        window._record_result("W1", 0)
        wait(window)
        current_box, last_box = "W2", "W1"
    with patch("main_menu.QFileDialog.getOpenFileName", return_value=(str(path), "")):
        window._load_tournament()
    assert window._active_assignments(window.document.state) == {current_box: 1}
    expected = f"Do you want to return table 1 assignment from {current_box} back to {last_box}?"
    with patch(
        "main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes
    ) as confirm:
        window._undo_result()
    confirm.assert_called_once_with("Undo Last Action?", expected)
    assert window.document.state == original
    assert load_document(path).state == original


def test_start_cancel_and_initial_save_failure_keep_setup(window: MainMenu, tmp_path: Path) -> None:
    window.single_button.click()
    with patch("main_menu.QFileDialog.getSaveFileName", return_value=("", "")):
        window._show_preview("Single Elimination", ["A", "B"], 1)
    assert window.pages.currentWidget() is window.player_entry
    with (
        patch("main_menu.save_document", side_effect=OSError("disk full")),
        patch("main_menu.MainMenu._show_warning") as warning,
    ):
        start(window, tmp_path / "failed.json")
    warning.assert_called_once()
    assert window.pages.currentWidget() is window.player_entry
    assert window.tournament is None


def test_failed_result_and_undo_preserve_memory_and_file(window: MainMenu, tmp_path: Path) -> None:
    path = tmp_path / "tournament.json"
    start(window, path)
    original = window.tournament
    contents = path.read_bytes()
    with (
        patch("main_menu.save_document", side_effect=OSError("disk full")),
        patch("main_menu.MainMenu._show_warning"),
    ):
        window._record_result("W1", 0)
    assert window.tournament is original
    assert path.read_bytes() == contents
    window._record_result("W1", 0)
    completed = window.tournament
    contents = path.read_bytes()
    with (
        patch("main_menu.save_document", side_effect=OSError("disk full")),
        patch("main_menu.MainMenu._show_warning"),
        patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes),
    ):
        window.bracket_view.undo_button.click()
    assert window.tournament is completed
    assert path.read_bytes() == contents
    assert window.bracket_view.undo_button.isEnabled()


def test_undo_cancel_and_shortcut(window: MainMenu, tmp_path: Path) -> None:
    path = tmp_path / "tournament.json"
    start(window, path)
    original = window.tournament
    window._record_result("W1", 0)
    completed = window.tournament
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.No):
        window.bracket_view.undo_button.click()
    assert window.tournament is completed
    window.bracket_view.undo_button.setFocus()
    QApplication.processEvents()
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes):
        QTest.keyClick(
            window.bracket_view.undo_button, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier
        )
    assert window.tournament == original


def test_legacy_file_is_exact_and_viewing_only(window: MainMenu, tmp_path: Path) -> None:
    start(window, tmp_path / "new.json")
    state = window.tournament
    assert isinstance(state, TournamentState)
    path = tmp_path / "legacy.json"
    save_tournament(path, state)
    with patch("main_menu.QFileDialog.getOpenFileName", return_value=(str(path), "")):
        window._load_tournament()
    window._record_result("W1", 0)
    assert window.tournament == state
    assert not window.bracket_view.save_action.isEnabled()
    assert not window.bracket_view.undo_button.isEnabled()
    assert "Viewing only" in window.bracket_view.file_label.text()


def _assert_chip_recap(window: MainMenu) -> None:
    assert not window.chip_view.recap.isHidden()
    assert window.chip_view.splitter.isHidden()
    _assert_recap_layout(window, window.chip_view)


def _assert_recap_tables(view: BracketView | ChipView) -> QTreeWidget:
    tables = {table.headerItem().text(0): table for table in view.recap.findChildren(QTreeWidget)}
    players = tables["Player"]
    assert [players.headerItem().text(i) for i in range(players.columnCount())] == [
        "Player",
        "Played",
        "Wins",
        "Losses",
        "Win %",
        "Best streak",
    ]
    history = tables["Match"]
    assert [history.headerItem().text(i) for i in range(history.columnCount())] == [
        "Match",
        "Players",
        "Duration",
    ]
    return history


def test_chip_recap_compact_tables_and_winner_positions(window: MainMenu) -> None:
    with patch("chip_tournament.shuffle"):
        state = start_chip_tournament(["Same", "Same", "Chris", "Dana"], [1] * 4, 2)
        state = record_chip_result(state, "R1M1", 1)
        state = withdraw_chip_player(state, 3)
        state = record_chip_result(state, "R2M1", 1)
    window._present_chip_tournament(state)
    history = _assert_recap_tables(window.chip_view)
    results = [("Same vs Same", 1), ("Chris vs Dana", 0), ("Same vs Chris", 0)]
    assert history.topLevelItemCount() == len(results)
    for row, (names, winner) in enumerate(results):
        item = history.topLevelItem(row)
        assert item is not None
        assert item.text(1) == names
        assert item.data(1, Qt.ItemDataRole.UserRole) == (names.split(" vs "), winner)
        assert item.text(2)


@pytest.mark.parametrize("reset_winner", [None, 0, 4])
def test_double_recap_breaks_equal_wins_by_bracket_advancement(
    window: MainMenu,
    reset_winner: int | None,
) -> None:
    draw = build_preview(
        ["Alex", "Zed", "Casey", "Drew", "Ellis", "Frankie", "Gray", "Harper"],
        "Double Elimination",
    )
    results = [
        ("W1", 0),
        ("W2", 2),
        ("W3", 4),
        ("W4", 6),
        ("W5", 0),
        ("W6", 4),
        ("W7", 0),
        ("L1", 1),
        ("L2", 5),
        ("L3", 1),
        ("L4", 5),
        ("L5", 1),
        ("L6", 4),
        ("GF", 0 if reset_winner is None else 4),
    ]
    if reset_winner is not None:
        results.append(("RESET", reset_winner))
    state = TournamentState(
        draw,
        draw.names,
        2,
        draw_locked=True,
        progress=tuple(
            MatchProgress(identifier, "completed", winner) for identifier, winner in results
        ),
    )
    window._present_tournament(state)
    table = next(
        table
        for table in window.bracket_view.recap.findChildren(QTreeWidget)
        if table.headerItem().text(0) == "Player"
    )
    names = [
        item.text(0)
        for index in range(table.topLevelItemCount())
        if (item := table.topLevelItem(index)) is not None
    ]
    winner, runner_up = (
        ("Ellis", "Alex") if reset_winner == draw.names.index("Ellis") else ("Alex", "Ellis")
    )
    assert names[0] == winner
    assert names.index(runner_up) < names.index("Zed")
    table.sortItems(5, Qt.SortOrder.DescendingOrder)
    table.sortItems(2, Qt.SortOrder.DescendingOrder)
    names = [
        item.text(0)
        for index in range(table.topLevelItemCount())
        if (item := table.topLevelItem(index)) is not None
    ]
    assert names[0] == winner
    assert names.index(runner_up) < names.index("Zed")


def _assert_podium_alignment(content: RecapContent) -> None:
    # Resizing the podium queues another layout pass for the three places.
    QApplication.processEvents()
    second, winner, third = content.podium.steps
    for place, title in [(second, "2nd place"), (winner, "Winner"), (third, "3rd place")]:
        text = place.name_label.text()
        assert "\n" not in text
        assert place.name_label.toolTip() == ""
        names = text.replace(" | ", ", ")
        assert place.accessibleName() == f"{title}: {names}"
        assert place.number_label.text() == str(place.rank)
        assert place.number_label.fontMetrics().height() <= place.number_label.height()
        assert place.name_label.geometry().bottom() < place.block.y()
    assert winner.block.height() > second.block.height() > third.block.height()
    height = content.podium.height() - 12
    assert winner.block.height() == round(height * 0.65)
    assert winner.name_label.font().pointSizeF() == pytest.approx(
        max(16, min(44, height * 0.13)), abs=0.1
    )
    top = min(place.y() for place in content.podium.steps)
    bottom = content.podium.height() - winner.geometry().bottom() - 1
    assert abs(top - bottom) <= 1
    assert len({place.geometry().bottom() for place in content.podium.steps}) == 1


def _assert_recap_layout(window: MainMenu, view: BracketView | ChipView) -> None:
    assert view.title_label.text() == (
        "Chip Tournament" if isinstance(view, ChipView) else "Tournament"
    )
    content = view.recap.widget()
    assert isinstance(content, RecapContent)
    labels = [label.text() for label in content.findChildren(QLabel)]
    assert "Champion’s path" not in labels
    assert {"Winner", "2nd place", "3rd place"}.isdisjoint(labels)
    assert "Event totals" not in labels
    assert "Tournament highlights" not in labels
    assert not any(text.startswith("Champion ·") for text in labels)
    layout = view.layout()
    assert layout is not None
    if hasattr(view, "header"):
        assert layout.indexOf(view.header) == 0
    else:
        assert layout.indexOf(view.file_label) == layout.indexOf(view.summary_label) + 1
    splitter = content.findChild(QSplitter)
    assert splitter is not None
    window.resize(1920, 1080)
    QApplication.processEvents()
    assert splitter.orientation() == Qt.Orientation.Horizontal
    _assert_podium_alignment(content)
    assert splitter.mapTo(window, QPoint()).y() >= window.height() // 2
    assert splitter.height() <= window.height() // 2
    assert content.findChild(QLabel, "podiumWinnerName") is not None
    window.resize(1280, 800)
    QApplication.processEvents()
    assert splitter.orientation() == Qt.Orientation.Vertical
    _assert_podium_alignment(content)
    assert splitter.mapTo(window, QPoint()).y() >= window.height() // 2
    assert splitter.height() <= window.height() // 2


@pytest.mark.parametrize(
    "format_,finals",
    [
        ("Single Elimination", [("W3", 0)]),
        ("Double Elimination", [("W3", 0), ("L1", 1), ("L2", 1), ("GF", 0)]),
        ("Double Elimination", [("W3", 0), ("L1", 1), ("L2", 1), ("GF", 1), ("RESET", 0)]),
        ("Double Elimination", [("W3", 0), ("L1", 1), ("L2", 1), ("GF", 1), ("RESET", 1)]),
    ],
)
def test_bracket_recap_finish_reload_and_undo(
    window: MainMenu,
    tmp_path: Path,
    format_: str,
    finals: list[tuple[str, int]],
) -> None:
    path = tmp_path / "single-recap.json"
    start(window, path, format_)
    assert window.bracket_view.recap.isHidden()
    for identifier, winner in [("W1", 0), ("W2", 2), *finals]:
        window._record_result(identifier, winner)
        wait(window)
        if identifier == "GF" and finals[-1][0] == "RESET":
            assert window.bracket_view.recap.isHidden()
    assert not window.bracket_view.recap.isHidden()
    assert window.bracket_view.graphics.isHidden()
    history = _assert_recap_tables(window.bracket_view)
    if format_ == "Double Elimination":
        ids = [row.text(0) for row in history.findItems("*", Qt.MatchFlag.MatchWildcard)]
        assert "F1" in ids and "GF" not in ids and "RESET" not in ids
        assert ("F2" in ids) == (finals[-1][0] == "RESET")
    first = history.topLevelItem(0)
    assert first is not None
    assert first.data(1, Qt.ItemDataRole.UserRole) == (["A", "B"], 0)
    _assert_recap_layout(window, window.bracket_view)
    window.bracket_view.recap_button.click()
    assert not window.bracket_view.graphics.isHidden()
    with patch("main_menu.QFileDialog.getOpenFileName", return_value=(str(path), "")):
        window._load_tournament()
    wait(window)
    assert not window.bracket_view.recap.isHidden()
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes):
        window.bracket_view.undo_button.click()
    wait(window)
    assert window.bracket_view.recap.isHidden()
    assert not window.bracket_view.graphics.isHidden()
    assert window.bracket_view.recap_button.isHidden()


def test_chip_round_and_champion_undo_survive_reload(window: MainMenu, tmp_path: Path) -> None:
    path = tmp_path / "chips.json"
    window.player_entry.restore_chip_setup(["Same"] * 4, [1] * 4, 2)
    with (
        patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(path), "")),
        patch("chip_tournament.shuffle"),
    ):
        window._show_preview("Chip Tournament", ["Same"] * 4, 2)
    original = window.chip_tournament
    assert window.chip_view.recap.isHidden()
    window._record_chip_result("R1M1", 0)
    with patch("chip_tournament.shuffle"):
        window._record_chip_result("R1M2", 2)
    second_round = window.chip_tournament
    window._record_chip_result("R2M1", 0)
    assert window.chip_view.status_label.text() == "Winner: Same"
    _assert_chip_recap(window)
    with (
        patch("main_menu.QFileDialog.getOpenFileName", return_value=(str(path), "")),
        patch("chip_tournament.shuffle", side_effect=AssertionError("redraw")),
    ):
        window._load_tournament()
    assert not window.chip_view.recap.isHidden()
    assert window._undo_description() == (
        "Do you want to return table 1 assignment from unassigned back to R2M1?"
    )
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes):
        window.chip_view.undo_button.click()
        assert window.chip_tournament == second_round
        assert window.chip_view.recap.isHidden()
        assert not window.chip_view.splitter.isHidden()
        description = window._undo_description()
        assert description == (
            "Do you want to return table 2 assignment from unassigned back to R1M2?"
        )
        window.chip_view.undo_button.click()
        window.chip_view.undo_button.click()
    assert window.chip_tournament == original
    assert load_document(path).state == original


def test_podium_renders_tied_players_on_single_row(window: MainMenu) -> None:
    single_draw = build_preview(["A", "B", "C", "D"], "Single Elimination")
    single = TournamentState(
        single_draw,
        single_draw.names,
        2,
        draw_locked=True,
        progress=(
            MatchProgress("W1", "completed", 0),
            MatchProgress("W2", "completed", 2),
            MatchProgress("W3", "completed", 0),
        ),
    )
    window._present_tournament(single)
    single_content = window.bracket_view.recap.widget()
    assert isinstance(single_content, RecapContent)
    assert [step.name_label.text() for step in single_content.podium.steps] == ["C", "A", "B | D"]
    assert single_content.podium.steps[2].name_label.toolTip() == ""
    assert single_content.podium.steps[2].accessibleName() == "3rd place: B, D"

    double_draw = build_preview(
        ["A", "B", "C", "D", "E", "F", "G", "H"],
        "Double Elimination",
    )
    double_results = [
        ("W1", "completed", 0),
        ("W2", "completed", 2),
        ("W3", "completed", 4),
        ("W4", "completed", 6),
        ("W5", "completed", 0),
        ("W6", "completed", 4),
        ("W7", "completed", 0),
        ("L1", "completed", 1),
        ("L2", "completed", 5),
        ("L3", "completed", 1),
        ("L4", "completed", 5),
        ("L5", "forfeit", 1),
        ("L6", "forfeit", 4),
        ("GF", "completed", 0),
    ]
    double = TournamentState(
        double_draw,
        double_draw.names,
        2,
        draw_locked=True,
        withdrawn=(1, 5),
        progress=tuple(
            MatchProgress(identifier, status, winner)
            for identifier, status, winner in double_results
        ),
    )
    window._present_tournament(double)
    double_content = window.bracket_view.recap.widget()
    assert isinstance(double_content, RecapContent)
    assert [step.name_label.text() for step in double_content.podium.steps] == ["E", "A", "G | C"]
    assert double_content.podium.steps[2].name_label.toolTip() == ""

    with patch("chip_tournament.shuffle"):
        chip = start_chip_tournament(["A", "B", "C", "D"], [1] * 4, 2)
        chip = record_chip_result(chip, "R1M1", 0)
        chip = record_chip_result(chip, "R1M2", 2)
        chip = record_chip_result(chip, "R2M1", 0)
    window._present_chip_tournament(chip)
    chip_content = window.chip_view.recap.widget()
    assert isinstance(chip_content, RecapContent)
    assert [step.name_label.text() for step in chip_content.podium.steps] == ["C", "A", "B | D"]
    assert chip_content.podium.steps[2].name_label.toolTip() == ""
    assert chip_content.podium.steps[2].accessibleName() == "3rd place: B, D"


def test_save_as_switches_path_only_on_success(window: MainMenu, tmp_path: Path) -> None:
    original = tmp_path / "original.json"
    copy = tmp_path / "copy.json"
    start(window, original)
    window._record_result("W1", 0)
    with (
        patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(copy), "")),
        patch("main_menu.save_document", side_effect=OSError("disk full")),
        patch("main_menu.MainMenu._show_warning"),
    ):
        window._save_tournament()
    assert window.tournament_path == original
    with patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(copy), "")):
        window._save_tournament()
    assert window.tournament_path == copy
    assert load_document(copy) == load_document(original)
    old_contents = original.read_bytes()
    window._record_result("W2", 2)
    assert original.read_bytes() == old_contents
    assert [
        record.match_id
        for record in load_document(copy).history
        if isinstance(record, ResultRecord)
    ] == ["W1", "W2"]


def test_initial_overwrite_cancel_keeps_existing_file(window: MainMenu, tmp_path: Path) -> None:
    path = tmp_path / "existing.json"
    path.write_text("existing", encoding="utf-8")
    with (
        patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(path), "")),
        patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.No),
        patch("main_menu.shuffle_names") as shuffle,
    ):
        window._show_preview("Single Elimination", ["A", "B"], 1)
    shuffle.assert_not_called()
    assert path.read_text(encoding="utf-8") == "existing"
    assert window.tournament is None


def test_pending_schedule_blocks_actions_and_failure_retains_state(
    window: MainMenu, tmp_path: Path
) -> None:
    path = tmp_path / "tournament.json"
    start(window, path, "Double Elimination")
    original = window.tournament
    contents = path.read_bytes()
    release = Event()

    def fail(state: TournamentState) -> None:
        assert release.wait(timeout=3)
        raise ValueError("scheduler failed")

    with (
        patch("main_menu.schedule_tables", side_effect=fail),
        patch("main_menu.MainMenu._show_warning") as warning,
    ):
        window._record_result("W1", 0)
        try:
            assert window.bracket_view.scheduling
            assert not window.bracket_view.save_action.isEnabled()
            assert not window.bracket_view.undo_button.isEnabled()
            assert not window.bracket_view.back_button.isEnabled()
            window._record_result("W2", 2)
            window._save_tournament()
            window._undo_result()
            assert window.tournament is original
            assert path.read_bytes() == contents
        finally:
            release.set()
            wait(window)
    warning.assert_called_once()
    assert window.tournament is original
    assert path.read_bytes() == contents
    assert window.bracket_view.save_action.isEnabled()


def test_stale_failure_does_not_cancel_current_transaction(
    window: MainMenu, tmp_path: Path
) -> None:
    start(window, tmp_path / "tournament.json")
    document = window.document
    with patch("main_menu.MainMenu._show_warning") as warning:
        window._schedule_failed("old failure", window._schedule_generation - 1)
    warning.assert_not_called()
    assert window.document is document


@pytest.mark.parametrize("page", ["setup", "single", "double", "chip", "legacy"])
@pytest.mark.parametrize("answer", [QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No])
def test_return_to_menu_requires_confirmation(
    window: MainMenu, tmp_path: Path, page: str, answer: QMessageBox.StandardButton
) -> None:
    view = (
        window.player_entry
        if page == "setup"
        else window.chip_view
        if page == "chip"
        else window.bracket_view
    )
    if page == "setup":
        window.single_button.click()
    elif page == "chip":
        window.player_entry.restore_chip_setup(["A", "B"], [1, 1], 1)
        with patch(
            "main_menu.QFileDialog.getSaveFileName", return_value=(str(tmp_path / "chip.json"), "")
        ):
            window._show_preview("Chip Tournament", ["A", "B"], 1)
    else:
        format_ = "Double Elimination" if page == "double" else "Single Elimination"
        start(window, tmp_path / "tournament.json", format_)
        if page == "legacy":
            assert isinstance(window.tournament, TournamentState)
            legacy = tmp_path / "legacy.json"
            save_tournament(legacy, window.tournament)
            with patch("main_menu.QFileDialog.getOpenFileName", return_value=(str(legacy), "")):
                window._load_tournament()
    state = (window.tournament, window.chip_tournament, window.document, window.tournament_path)
    contents = window.tournament_path.read_bytes() if window.tournament_path else None
    with patch("main_menu.MainMenu._confirm_action", return_value=answer) as question:
        view.back_button.click()
    question.assert_called_once()
    assert question.call_args.args[0] == "Return to Main Menu?"
    expected = window.menu_page if answer == QMessageBox.StandardButton.Yes else view
    assert window.pages.currentWidget() is expected
    assert state == (
        window.tournament,
        window.chip_tournament,
        window.document,
        window.tournament_path,
    )
    if window.tournament_path:
        assert window.tournament_path.read_bytes() == contents


def test_dismissing_menu_confirmation_keeps_tournament_open(
    window: MainMenu, tmp_path: Path
) -> None:
    start(window, tmp_path / "tournament.json")
    defaults = []

    def dismiss() -> None:
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QMessageBox)
        defaults.append(dialog.defaultButton() == dialog.button(QMessageBox.StandardButton.No))
        QTest.keyClick(dialog, Qt.Key.Key_Escape)

    QTimer.singleShot(0, dismiss)
    window.bracket_view.back_button.click()
    assert defaults == [True]
    assert window.pages.currentWidget() is window.bracket_view


def _message_metrics(window: MainMenu, path: Path, action: str) -> tuple[QSize, float]:
    messages = {
        "undo": ("Undo Last Action?", window._undo_description()),
        "menu": ("Return to Main Menu?", "Return to the main menu?"),
        "replace": ("Replace Saved Tournament?", f"Replace {path.name}?"),
        "warning": ("Warning", "Example warning."),
    }
    title, text = messages[action]
    reference = QMessageBox(
        QMessageBox.Icon.Warning if action == "warning" else QMessageBox.Icon.Question,
        title,
        text,
        QMessageBox.StandardButton.Ok
        if action == "warning"
        else QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        window,
    )
    reference.show()
    QApplication.processEvents()
    size = reference.size()
    font_size = reference.font().pointSizeF()
    reference.hide()
    reference.deleteLater()
    return size, font_size


def _request_dialog(window: MainMenu, path: Path, action: str) -> None:
    if action == "undo":
        window.bracket_view.undo_button.click()
    elif action == "replace":
        window._confirm_overwrite(path)
    elif action == "warning":
        window._show_warning("Warning", "Example warning.")
    else:
        window.bracket_view.back_button.click()


@pytest.mark.parametrize("action", ["undo", "menu", "replace", "warning"])
def test_operator_dialogs_scale_their_natural_size_without_large_empty_boxes(
    window: MainMenu, tmp_path: Path, action: str
) -> None:
    start(window, tmp_path / "tournament.json")
    window._record_result("W1", 0)
    original_size, original_font = _message_metrics(window, tmp_path / "tournament.json", action)
    sizes = []
    fonts: list[float] = []
    buttons_fit: list[bool] = []
    defaults = []

    def inspect_and_cancel() -> None:
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QMessageBox)
        sizes.append(dialog.size())
        fonts.extend(
            label.font().pointSizeF() for label in dialog.findChildren(QLabel) if label.text()
        )
        fonts.extend(button.font().pointSizeF() for button in dialog.buttons())
        fonts.extend(editor.font().pointSizeF() for editor in dialog.findChildren(QTextEdit))
        buttons_fit.extend(
            button.width() >= button.sizeHint().width() for button in dialog.buttons()
        )
        default = (
            QMessageBox.StandardButton.Ok if action == "warning" else QMessageBox.StandardButton.No
        )
        defaults.append(dialog.defaultButton() == dialog.button(default))
        dialog.button(default).click()

    QTimer.singleShot(0, inspect_and_cancel)
    _request_dialog(window, tmp_path / "tournament.json", action)
    assert (
        round(original_size.width() * 1.5)
        <= sizes[0].width()
        <= round(original_size.width() * 1.5) + 32
    )
    assert (
        round(original_size.height() * 1.5)
        <= sizes[0].height()
        <= round(original_size.height() * 1.5) + 100
    )
    assert fonts and all(font == pytest.approx(original_font * 1.5) for font in fonts)
    assert all(buttons_fit)
    assert defaults == [True]
    assert window.pages.currentWidget() is window.bracket_view


@pytest.mark.parametrize(
    "text",
    [
        "Disk full.",
        "A file error with <literal text> and & symbols.\n" * 3,
        "A longer file error with <literal text> and & symbols. " * 12,
    ],
)
def test_error_messages_keep_native_labels_and_readable_text(
    window: MainMenu, tmp_path: Path, text: str
) -> None:
    start(window, tmp_path / "tournament.json")
    messages = []
    readable = []
    text_editors = []

    def inspect_and_close() -> None:
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QMessageBox)
        label = dialog.findChild(QLabel, "qt_msgbox_label")
        assert label is not None
        assert dialog.textFormat() == Qt.TextFormat.PlainText
        messages.append(label.text())
        # Qt chooses wrapping based on the platform's fonts, style, and available width.
        readable.append(
            label.wordWrap()
            or all(
                label.fontMetrics().horizontalAdvance(line) <= label.contentsRect().width()
                for line in text.splitlines()
            )
        )
        text_editors.append(bool(dialog.findChildren(QTextEdit)))
        dialog.button(QMessageBox.StandardButton.Ok).click()

    QTimer.singleShot(0, inspect_and_close)
    window._show_warning("Could Not Save Tournament", text)
    assert messages == [text]
    assert readable == [True]
    assert text_editors == [False]


def _first_active_player(window: MainMenu, format_: str) -> int:
    if format_ == "Chip Tournament":
        assert window.chip_tournament is not None
        return window.chip_tournament.rounds[0].matches[0].players[0]
    from tournament_state import match_players

    assert window.tournament is not None
    active = next(item for item in window.tournament.progress if item.status == "in_progress")
    player = match_players(window.tournament, active.match_id)[0]
    assert player is not None
    return player


def _click_hold_in_dialog(player_index: int, expected_label: str) -> None:
    dialog = QApplication.activeModalWidget()
    assert isinstance(dialog, _PlayersDialog)
    item = dialog.roster.topLevelItem(player_index)
    assert item is not None
    if expected_label == "Resume":
        assert item.text(1) == "On hold"
    dialog.roster.setCurrentItem(item)
    assert dialog.hold_button.isEnabled()
    assert dialog.hold_button.text() == expected_label
    dialog.hold_button.click()


def _assert_held_ui(window: MainMenu, format_: str, active_player: int) -> None:
    if format_ == "Chip Tournament":
        assert window.chip_tournament is not None
        assert window.chip_tournament.players[active_player].on_hold is True
        assert window.chip_tournament.rounds[0].matches[0].table_number is None
        assert window.chip_tournament.rounds[0].matches[1].table_number == 1
        assert "on hold" in window.chip_view.status_label.text()
        assert any(
            (row := window.chip_view.leaderboard.topLevelItem(i)) is not None
            and "On hold" in row.text(0)
            for i in range(window.chip_view.leaderboard.topLevelItemCount())
        )
        return
    assert window.tournament is not None
    assert active_player in window.tournament.on_hold
    assert "on hold" in window.bracket_view.status_label.text()
    active_after = [item for item in window.tournament.progress if item.status == "in_progress"]
    assert len(active_after) == 1


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination", "Chip Tournament"])
def test_players_dialog_hold_resume_reload_and_undo(
    window: MainMenu, tmp_path: Path, format_: str
) -> None:
    path = tmp_path / "hold.json"
    with (
        patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(path), "")),
        patch("main_menu.shuffle_names", side_effect=lambda names: names),
    ):
        if format_ == "Chip Tournament":
            window.player_entry.restore_chip_setup(["A", "B", "C", "D"], [3] * 4, 1)
        window._show_preview(format_, ["A", "B", "C", "D"], 1)
    wait(window)
    original = window.document
    active_player = _first_active_player(window, format_)

    QTimer.singleShot(0, lambda: _click_hold_in_dialog(active_player, "Put on Hold"))
    with patch("main_menu.MainMenu._confirm_action") as confirm:
        window._show_players()
    wait(window)
    confirm.assert_not_called()
    held_doc = window.document
    assert load_document(path) == held_doc
    assert "putting" in window._undo_description()
    assert "table assignments" in window._undo_description()
    _assert_held_ui(window, format_, active_player)

    QTimer.singleShot(0, lambda: _click_hold_in_dialog(active_player, "Resume"))
    window._show_players()
    wait(window)
    assert load_document(path) == window.document
    assert "resuming" in window._undo_description()

    with patch("main_menu.QFileDialog.getOpenFileName", return_value=(str(path), "")):
        window._load_tournament()
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes):
        window._undo_result()
        assert window.document == held_doc
        window._undo_result()
    assert window.document == original


def test_hold_schedule_failure_preserves_tournament(window: MainMenu, tmp_path: Path) -> None:
    path = tmp_path / "hold-failure.json"
    start(window, path)
    original = window.document
    contents = path.read_bytes()
    with (
        patch("main_menu.schedule_tables", side_effect=RuntimeError("scheduler failed")),
        patch("main_menu.MainMenu._show_warning") as warning,
    ):
        window._set_player_hold(0, on_hold=True)
    warning.assert_called_once()
    assert window.document == original
    assert path.read_bytes() == contents
    assert window.bracket_view.players_button.isEnabled()


def _first_active_match_players(window: MainMenu, format_: str) -> tuple[str, tuple[int, int]]:
    if format_ == "Chip Tournament":
        assert window.chip_tournament is not None
        match = window.chip_tournament.rounds[0].matches[0]
        return match.identifier, match.players
    from tournament_state import match_players

    assert window.tournament is not None
    active = next(item for item in window.tournament.progress if item.status == "in_progress")
    first, second = match_players(window.tournament, active.match_id)
    assert first is not None and second is not None
    return active.match_id, (first, second)


_HOLD_BLINK_MS = 800


def _assert_chip_card_resume(window: MainMenu, match_id: str, targets: tuple[int, ...]) -> None:
    card = window.chip_view.match_cards[match_id]
    assert card.toolTip() == ""
    assert not hasattr(card, "status_label")
    assert "#facc15" in card.badge_label.styleSheet()
    assert card.badge_label.text() == "On Hold"
    assert ":" in card.timer_label.text()
    for other_id, other in window.chip_view.match_cards.items():
        if (
            other_id != match_id
            and not other.held_players
            and other.badge_label.text() == "Waiting"
        ):
            assert other.badge_label.styleSheet() == ""
    assert all(label.alignment() & Qt.AlignmentFlag.AlignHCenter for label in card.player_labels)
    assert window.chip_view._hold_blink.isActive()
    assert window.chip_view._hold_blink.interval() == _HOLD_BLINK_MS
    window.chip_view._toggle_hold_color()
    assert "#ffffff" in card.badge_label.styleSheet()
    held_doc = window.document
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.No):
        card.click()
    assert window.document == held_doc
    with patch(
        "main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes
    ) as confirm:
        card.click()
    wait(window)
    assert confirm.call_args.kwargs["confirm_label"] == "Resume"
    assert not window.chip_view._hold_blink.isActive()
    assert window.chip_tournament is not None
    assert all(not window.chip_tournament.players[p].on_hold for p in targets)
    assert window.chip_tournament.rounds[0].matches[0].table_number is not None


def _assert_bracket_card_resume(window: MainMenu, match_id: str) -> None:
    card = window.bracket_view.match_cards[match_id]
    assert card.held_players
    assert card.toolTip() == ""
    assert not hasattr(card, "status_label")
    assert window.bracket_view._hold_blink.isActive()
    assert window.bracket_view._hold_blink.interval() == _HOLD_BLINK_MS
    assert card.badge_label.text() == "On Hold"
    assert "#facc15" in card.badge_label.styleSheet()
    assert ":" in card.timer_label.text()
    assert all("On hold" not in label.text() for label in card.player_labels)
    window.bracket_view._toggle_hold_color()
    assert "#ffffff" in card.badge_label.styleSheet()
    held_doc = window.document
    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.No):
        card.click()
    assert window.document == held_doc
    with patch(
        "main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes
    ) as confirm:
        card.click()
    wait(window)
    assert confirm.call_args.kwargs["confirm_label"] == "Resume"
    assert not window.bracket_view._hold_blink.isActive()
    assert not window.bracket_view.match_cards[match_id].held_players
    assert window.tournament is not None
    assert not window.tournament.on_hold
    assert any(
        item.match_id == match_id and item.status == "in_progress"
        for item in window.tournament.progress
    )


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination", "Chip Tournament"])
@pytest.mark.parametrize("hold_both", [False, True])
def test_held_match_card_pulses_tooltip_and_resumes_on_click(
    window: MainMenu, tmp_path: Path, format_: str, hold_both: bool
) -> None:
    path = tmp_path / "card-resume.json"
    with (
        patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(path), "")),
        patch("main_menu.shuffle_names", side_effect=lambda names: names),
    ):
        if format_ == "Chip Tournament":
            window.player_entry.restore_chip_setup(["A", "B", "C", "D"], [3] * 4, 2)
        window._show_preview(format_, ["A", "B", "C", "D"], 2)
    wait(window)
    match_id, pair = _first_active_match_players(window, format_)
    targets = pair if hold_both else (pair[0],)
    for player in targets:
        window._set_player_hold(player, on_hold=True)
        wait(window)
    if format_ == "Chip Tournament":
        _assert_chip_card_resume(window, match_id, targets)
    else:
        _assert_bracket_card_resume(window, match_id)
    assert load_document(path) == window.document


def test_bracket_match_card_player_names_are_centered(window: MainMenu, tmp_path: Path) -> None:
    start(window, tmp_path / "centered.json")
    card = window.bracket_view.match_cards["W1"]
    assert {label.text() for label in card.player_labels} == {"A", "B"}
    assert all(label.alignment() & Qt.AlignmentFlag.AlignHCenter for label in card.player_labels)
    for label in card.player_labels:
        assert label.geometry().center().x() == pytest.approx(card.rect().center().x(), abs=1.0)


@pytest.mark.parametrize("format_", ["Single Elimination", "Double Elimination"])
def test_elimination_and_chip_cards_use_same_widget_and_text_positions(
    window: MainMenu, tmp_path: Path, format_: str
) -> None:
    from match_card import MatchCard

    window.resize(1920, 1080)
    with (
        patch(
            "main_menu.QFileDialog.getSaveFileName",
            return_value=(str(tmp_path / "bracket.json"), ""),
        ),
        patch("main_menu.shuffle_names", side_effect=lambda names: names),
    ):
        window._show_preview(format_, ["Alice", "Bob", "Carol", "Dana"], 2)
    wait(window)
    bracket_card = window.bracket_view.match_cards["W1"]

    with (
        patch(
            "main_menu.QFileDialog.getSaveFileName",
            return_value=(str(tmp_path / "chip.json"), ""),
        ),
        patch("chip_tournament.shuffle"),
    ):
        window.player_entry.restore_chip_setup(["Alice", "Bob", "Carol", "Dana"], [3] * 4, 2)
        window._show_preview("Chip Tournament", ["Alice", "Bob", "Carol", "Dana"], 2)
    wait(window)
    chip_card = window.chip_view.match_cards["R1M1"]
    chip_card.setFixedSize(bracket_card.size())
    QApplication.processEvents()

    assert type(bracket_card) is MatchCard
    assert type(chip_card) is MatchCard
    assert bracket_card.identifier_label.geometry().y() == chip_card.identifier_label.geometry().y()
    assert bracket_card.badge_label.geometry().y() == chip_card.badge_label.geometry().y()
    assert [label.geometry() for label in bracket_card.player_labels] == [
        label.geometry() for label in chip_card.player_labels
    ]
    assert bracket_card.timer_label.geometry().y() == chip_card.timer_label.geometry().y()


_GREEN_HEXES = {"#15803d", "#4ade80"}
_RED_HEXES = {"#dc2626", "#f87171"}


def test_standardized_bracket_card_states(window: MainMenu) -> None:
    from bracket_preview import build_preview
    from theme import THEME
    from tournament_state import MatchProgress, TournamentState, withdraw_player

    draw = build_preview(["A", "B", "C", "D"], "Double Elimination")
    state = TournamentState(
        draw,
        draw.names,
        1,
        progress=(
            MatchProgress("W1", "completed", winner_index=0, started_at_ms=0, finished_at_ms=65000),
            MatchProgress("W2", "in_progress", table_number=1, started_at_ms=0),
        ),
        draw_locked=True,
    )
    window.bracket_view.show_tournament(withdraw_player(state, 3))
    cards = window.bracket_view.match_cards
    assert cards["W1"].badge_label.text() == "Complete" and cards["W1"].muted
    assert cards["W1"].finalized
    assert f"background-color: {THEME.card_final}" in cards["W1"].styleSheet()
    assert cards["W1"].player_labels[0].palette().windowText().color().name() in _GREEN_HEXES
    assert cards["W2"].badge_label.text() == "Forfeit" and cards["W2"].muted
    assert cards["W2"].finalized
    assert f"background-color: {THEME.card_final}" in cards["W2"].styleSheet()
    assert cards["W2"].player_labels[0].palette().windowText().color().name() in _GREEN_HEXES
    assert cards["W2"].player_labels[1].palette().windowText().color().name() in _RED_HEXES
    assert cards["W2"].player_labels[1].text() == "D"
    assert cards["W3"].badge_label.text() == "Waiting" and not cards["W3"].muted
    assert not cards["W3"].finalized
    assert f"background-color: {THEME.card}" in cards["W3"].styleSheet()
    assert cards["RESET"].message_label is not None
    assert cards["RESET"].message_label.text() == "If loser's finalist wins F1"
    assert cards["RESET"].muted and not cards["RESET"].finalized


def test_standardized_chip_card_states(window: MainMenu) -> None:
    from chip_tournament import record_result as record_chip
    from chip_tournament import start_tournament
    from chip_tournament import withdraw_player as withdraw_chip
    from theme import THEME

    chip_state = start_tournament(["A", "B", "C", "D"], [2] * 4, 1)
    first_match, second_match = chip_state.rounds[0].matches
    withdrawn = withdraw_chip(chip_state, first_match.players[1])
    window.chip_view.show_tournament(withdrawn)
    assert first_match.identifier not in window.chip_view.match_cards
    row = window.chip_view.completed_table.topLevelItem(0)
    assert row is not None and row.text(0) == first_match.identifier and row.text(2) == "Forfeit"
    assert row.foreground(2).color().name() in _RED_HEXES
    waiting_card = window.chip_view.match_cards[second_match.identifier]
    assert waiting_card.badge_label.text() in {"Table 1", "Waiting"}
    assert not waiting_card.muted and not waiting_card.finalized
    expected_bg = THEME.active_bg if waiting_card.badge_kind == "active" else THEME.card
    assert f"background-color: {expected_bg}" in waiting_card.styleSheet()

    window.chip_view.show_tournament(
        record_chip(withdrawn, second_match.identifier, second_match.players[0])
    )
    window.chip_view.round_selector.setCurrentIndex(1)
    QApplication.processEvents()
    assert window.chip_view.match_scroll.isHidden() and not window.chip_view.match_cards
    assert not window.chip_view.completed_pane.isHidden()
    assert window.chip_view.completed_heading.text() == "Completed in Round 1 (2)"
    rows = {
        item.text(0): item
        for index in range(window.chip_view.completed_table.topLevelItemCount())
        if (item := window.chip_view.completed_table.topLevelItem(index)) is not None
    }
    forfeit_row = rows[first_match.identifier]
    assert forfeit_row.text(2) == "Forfeit"
    assert forfeit_row.foreground(2).color().name() in _RED_HEXES
    assert rows[second_match.identifier].text(2) == "Complete"


def _completed_rows(view: ChipView) -> list[tuple[str, str, str, str, object]]:
    rows: list[tuple[str, str, str, str, object]] = []
    for index in range(view.completed_table.topLevelItemCount()):
        item = view.completed_table.topLevelItem(index)
        assert item is not None
        rows.append(
            (
                item.text(0),
                item.text(1),
                item.text(2),
                item.text(3),
                item.data(1, Qt.ItemDataRole.UserRole),
            )
        )
    return rows


def test_chip_completed_panel_orders_newest_first_and_shows_forfeits(window: MainMenu) -> None:
    from chip_tournament import start_tournament

    names = ["Alice", "Bob", "Carol", "Dana", "Eve", "Frank", "Grace", "Hank"]
    with (
        patch("chip_tournament.shuffle"),
        patch("chip_tournament.time_ns", return_value=1_000_000_000_000),
    ):
        state = start_tournament(names, [3] * len(names), 2)
    view = window.chip_view
    view.resize(1400, 900)
    view.show_tournament(state)
    assert view.completed_pane.isHidden()

    state = withdraw_chip_player(state, 7)
    with patch("chip_tournament.time_ns", return_value=1_075_000_000_000):
        state = record_chip_result(state, "R1M2", 3)
    with patch("chip_tournament.time_ns", return_value=1_150_000_000_000):
        state = record_chip_result(state, "R1M1", 0)

    view.show_tournament(state)
    QApplication.processEvents()
    assert not view.completed_pane.isHidden()
    assert set(view.match_cards) == {"R1M3"}
    assert _completed_rows(view) == [
        ("R1M1", "Alice vs Bob", "Complete", "2:30", (["Alice", "Bob"], 0)),
        ("R1M2", "Carol vs Dana", "Complete", "1:15", (["Carol", "Dana"], 1)),
        ("R1M4", "Grace vs Hank", "Forfeit", "—", (["Grace", "Hank"], 0)),
    ]
    forfeit_row = view.completed_table.topLevelItem(2)
    assert forfeit_row is not None and forfeit_row.foreground(2).color().name() in _RED_HEXES
    assert view.completed_sort.currentText() == "Newest first"
    assert "Completed this round (3)" in view.completed_toggle.text()

    view.completed_sort.setCurrentIndex(1)
    assert view.completed_sort.currentText() == "Oldest first"
    assert [row[0] for row in _completed_rows(view)] == ["R1M2", "R1M1", "R1M4"]


def test_chip_completed_panel_collapses_and_expands(window: MainMenu) -> None:
    from chip_tournament import start_tournament

    with patch("chip_tournament.shuffle"):
        state = record_chip_result(start_tournament(["A", "B", "C", "D"], [2] * 4, 2), "R1M1", 0)
    view = window.chip_view
    view.resize(1400, 900)
    view.show_tournament(state)
    QApplication.processEvents()
    assert not view.completed_table.isHidden()
    assert view.completed_toggle.text().startswith("▾")

    view.completed_toggle.click()
    QApplication.processEvents()
    assert view.completed_table.isHidden() and view.completed_sort.isHidden()
    assert view.completed_toggle.text().startswith("▸")
    assert "collapsed" in view.completed_toggle.accessibleName()
    view._apply_scale(0.85)
    assert view.completed_pane.maximumHeight() == view._collapsed_completed_height()

    view.completed_toggle.click()
    QApplication.processEvents()
    assert not view.completed_table.isHidden() and not view.completed_sort.isHidden()
    assert view.completed_toggle.text().startswith("▾")
    assert "expanded" in view.completed_toggle.accessibleName()


def test_chip_completed_panel_updates_on_undo_and_round_switch(
    window: MainMenu, tmp_path: Path
) -> None:
    path = tmp_path / "chip_completed.json"
    names = ["A", "B", "C", "D"]
    window.player_entry.restore_chip_setup(names, [2] * 4, 2)
    with (
        patch("main_menu.QFileDialog.getSaveFileName", return_value=(str(path), "")),
        patch("chip_tournament.shuffle"),
    ):
        window._show_preview("Chip Tournament", names, 2)
    view = window.chip_view
    assert view.completed_pane.isHidden()

    window._record_chip_result("R1M1", 0)
    assert not view.completed_pane.isHidden() and [r[0] for r in _completed_rows(view)] == ["R1M1"]

    with patch("main_menu.MainMenu._confirm_action", return_value=QMessageBox.StandardButton.Yes):
        window._undo_result()
    assert view.completed_pane.isHidden() and "R1M1" in view.match_cards

    with patch("chip_tournament.shuffle"):
        window._record_chip_result("R1M1", 0)
        window._record_chip_result("R1M2", 2)
    assert view.completed_pane.isHidden()
    window._record_chip_result("R2M1", 0)
    assert [row[0] for row in _completed_rows(view)] == ["R2M1"]

    view.completed_toggle.click()
    assert view.completed_table.isHidden()
    view.round_selector.setCurrentIndex(1)
    QApplication.processEvents()
    assert view.match_scroll.isHidden() and not view.match_cards
    assert not view.completed_pane.isHidden() and not view.completed_table.isHidden()
    assert view.completed_heading.text() == "Completed in Round 1 (2)" and (
        view.completed_sort.currentText() == "Oldest first"
    )
    assert {row[0] for row in _completed_rows(view)} == {"R1M1", "R1M2"}
    view.round_selector.setCurrentIndex(0)
    QApplication.processEvents()
    assert not view.match_scroll.isHidden() and view.completed_table.isHidden()
    assert [row[0] for row in _completed_rows(view)] == ["R2M1"]


def test_chip_completed_sort_defaults_and_independent_mode_selection(window: MainMenu) -> None:
    from chip_tournament import start_tournament

    names = ["A", "B", "C", "D", "E", "F"]
    with (
        patch("chip_tournament.shuffle"),
        patch("chip_tournament.time_ns", return_value=1_000_000_000_000),
    ):
        state = start_tournament(names, [3] * len(names), 3)
    with patch("chip_tournament.time_ns", return_value=1_060_000_000_000):
        state = record_chip_result(state, "R1M2", 2)
    with patch("chip_tournament.time_ns", return_value=1_120_000_000_000):
        state = record_chip_result(state, "R1M1", 0)
    with (
        patch("chip_tournament.shuffle"),
        patch("chip_tournament.time_ns", return_value=1_180_000_000_000),
    ):
        state = record_chip_result(state, "R1M3", 4)
    with patch("chip_tournament.time_ns", return_value=1_240_000_000_000):
        state = record_chip_result(state, "R2M2", state.rounds[-1].matches[1].players[0])
    with patch("chip_tournament.time_ns", return_value=1_300_000_000_000):
        state = record_chip_result(state, "R2M1", state.rounds[-1].matches[0].players[0])

    view = window.chip_view
    view.show_tournament(state)
    assert view.completed_sort.currentText() == "Newest first"
    assert [row[0] for row in _completed_rows(view)] == ["R2M1", "R2M2"]

    view.round_selector.setCurrentIndex(1)
    QApplication.processEvents()
    assert view.completed_sort.currentText() == "Oldest first"
    assert [row[0] for row in _completed_rows(view)] == ["R1M2", "R1M1", "R1M3"]

    view.completed_sort.setCurrentIndex(0)
    assert [row[0] for row in _completed_rows(view)] == ["R1M3", "R1M1", "R1M2"]

    view.round_selector.setCurrentIndex(0)
    QApplication.processEvents()
    assert view.completed_sort.currentText() == "Newest first"
    assert [row[0] for row in _completed_rows(view)] == ["R2M1", "R2M2"]


def test_bracket_connector_turns_grey_when_left_card_is_finalized(window: MainMenu) -> None:
    from PySide6.QtWidgets import QGraphicsPathItem

    from bracket_preview import build_preview
    from match_card import muted_text
    from tournament_state import MatchProgress, TournamentState

    draw = build_preview(["A", "B", "C", "D"], "Single Elimination")
    state = TournamentState(
        draw,
        draw.names,
        1,
        progress=(
            MatchProgress("W1", "completed", winner_index=0),
            MatchProgress("W2", "in_progress", table_number=1),
        ),
        draw_locked=True,
    )
    window.bracket_view.show_tournament(state)
    view = window.bracket_view
    grey = muted_text(view.palette().base().color())
    connectors = [item for item in view.scene.items() if isinstance(item, QGraphicsPathItem)]

    def connector_color(source_id: str) -> str:
        rect = view.match_rects[source_id]
        item = next(
            path_item
            for path_item in connectors
            if path_item.path().pointAtPercent(0).x() == rect.right()
            and path_item.path().pointAtPercent(0).y() == rect.center().y()
        )
        return item.pen().color().name()

    assert connector_color("W1") == grey
    assert connector_color("W2") == "#ffffff"
