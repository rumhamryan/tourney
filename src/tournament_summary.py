"""Player and table counts with elapsed time for the whole tournament."""

from collections.abc import Iterable

from PySide6.QtWidgets import QLabel

from chip_tournament import ChipMatch
from tournament_state import MatchProgress, _timer_text


class TournamentSummary(QLabel):
    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self._summary = ""
        self._start: int | None = None
        self._finish: int | None = None

    def set_event(
        self,
        title: str,
        players: int,
        tables: int,
        *,
        matches: Iterable[ChipMatch | MatchProgress] | None,
        finished: bool,
    ) -> None:
        table_word = "table" if tables == 1 else "tables"
        self._summary = f"{title} · {players} players · {tables} {table_word}"
        self._start = self._finish = None
        if matches is None:
            self.setText(self._summary)
            return

        # Cache the event boundaries once per snapshot, independent of the visible matches.
        for match in matches:
            start, end = match.started_at_ms, match.finished_at_ms
            if start is not None and (self._start is None or start < self._start):
                self._start = start
            if finished and end is not None and (self._finish is None or end > self._finish):
                self._finish = end
        if self._start is None or (finished and self._finish is None):
            self._start = None
            self.setText(f"{self._summary} · Duration: Unavailable")
            return
        self.refresh()

    def duration_text(self) -> str:
        """Return just the formatted tournament duration for header stat chips."""
        if self._start is None:
            return "Unavailable" if "Duration: Unavailable" in self.text() else "—"
        return _timer_text(self._start, self._finish, hours=True)

    def refresh(self) -> None:
        if self._start is not None:
            duration = _timer_text(self._start, self._finish, hours=True)
            self.setText(f"{self._summary} · Duration: {duration}")
