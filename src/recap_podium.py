"""Shared podium standings and a recap split at the window's vertical midpoint."""

from collections import defaultdict

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QMoveEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QRadialGradient,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from chip_tournament import ChipTournament
from chip_tournament import champion_index as chip_winner
from theme import THEME
from tournament_state import TournamentState, champion_index, resolved_outcomes

Places = tuple[tuple[str, ...], ...]
_PODIUM_COUNT = 3
_NAME_GAP = 8


def podium_places(state: TournamentState | ChipTournament) -> Places:
    """Award competition ranks from elimination rounds, preserving shared places."""
    groups: dict[int, list[int]] = defaultdict(list)
    if isinstance(state, TournamentState):
        winner = champion_index(state)
        names = state.draw.names
        groups = _bracket_groups(state)
    else:
        winner = chip_winner(state)
        names = tuple(player.name for player in state.players)
        last_loss: dict[int, int] = {}
        for round_ in state.rounds:
            for chip_match in round_.matches:
                if chip_match.winner_index is not None and chip_match.disposition == "played":
                    loser = next(
                        index for index in chip_match.players if index != chip_match.winner_index
                    )
                    last_loss[loser] = round_.number
        for index, player in enumerate(state.players):
            if player.chips == 0 and player.withdrawn_round is None and index in last_loss:
                groups[last_loss[index]].append(index)
    return _ranked_names(names, winner, groups)


def _bracket_groups(state: TournamentState) -> dict[int, list[int]]:
    groups: dict[int, list[int]] = defaultdict(list)
    outcomes = resolved_outcomes(state)
    double = state.draw.tournament_format == "Double Elimination"
    terminal = "RESET" if "RESET" in outcomes else "GF"
    final_priority = max(match.round_number for match in state.draw.matches) + 1
    for match in state.draw.matches:
        if double and match.section != "Losers" and match.identifier != terminal:
            continue
        loser = outcomes.get(match.identifier, (None, None))[1]
        if loser is not None and loser not in state.withdrawn:
            priority = final_priority if match.section == "Finals" else match.round_number
            groups[priority].append(loser)
    return groups


def _ranked_names(
    names: tuple[str, ...], winner: int | None, groups: dict[int, list[int]]
) -> Places:
    places: list[tuple[str, ...]] = [(), (), ()]
    if winner is None:
        return tuple(places)
    places[0] = (names[winner],)
    rank = 1
    for round_number in sorted(groups, reverse=True):
        if rank >= _PODIUM_COUNT:
            break
        players = groups[round_number]
        places[rank] = tuple(names[index] for index in players)
        rank += len(players)
    return tuple(places)


def _label(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setWordWrap(True)
    label.setMinimumSize(0, 0)
    return label


class _PodiumPlace(QWidget):
    def __init__(self, rank: int, names: tuple[str, ...]) -> None:
        super().__init__()
        self.rank = rank
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_NAME_GAP)
        title = ["Winner", "2nd place", "3rd place"][rank - 1]
        joined = " | ".join(names)
        self.name_label = _label(joined if names else "Not awarded")
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.name_label.setObjectName("podiumWinnerName" if rank == 1 else f"podiumPlace{rank}")
        self.setAccessibleName(f"{title}: {', '.join(names) if names else 'Not awarded'}")
        layout.addWidget(self.name_label, 1)
        self.block = QFrame()
        self.block.setObjectName("podiumStep")
        styles = [
            ("#fbe493", "#d8a632", "#fef3c7", "#45310e"),
            ("#e6edf3", "#a7b5c4", "#ffffff", "#2b3440"),
            ("#ecc8aa", "#b88258", "#f7dec9", "#472d18"),
        ]
        top, bottom, highlight, num_color = styles[rank - 1]
        self.block.setStyleSheet(
            "QFrame#podiumStep {"
            " border-top-left-radius: 12px; border-top-right-radius: 12px;"
            " border-bottom-left-radius: 6px; border-bottom-right-radius: 6px;"
            f" border-top: 2px solid {highlight};"
            " background: qlineargradient(x1:0, y1:0, x2:0, y2:1, "
            f"stop:0 {top}, stop:1 {bottom}); }}"
        )
        block_layout = QVBoxLayout(self.block)
        block_layout.setContentsMargins(0, 0, 0, 0)
        self.number_label = _label(str(rank))
        self.number_label.setStyleSheet(f"color: {num_color}; background: transparent;")
        block_layout.addWidget(self.number_label)
        layout.addWidget(self.block)

    def fit(self, height: int) -> None:
        self.block.setFixedHeight(round(height * [0.65, 0.46, 0.31][self.rank - 1]))
        self._font(
            self.name_label, max(16, min(44 if self.rank == 1 else 32, height * 0.13)), bold=True
        )
        self._font(self.number_label, max(1, min(64, self.block.height() / 2)), bold=True)

    def _content_height(self) -> int:
        return self.name_label.heightForWidth(self.width()) + _NAME_GAP + self.block.height()

    @staticmethod
    def _font(label: QLabel, size: float, *, bold: bool) -> None:
        font = QFont(label.font())
        font.setPointSizeF(size)
        font.setBold(bold)
        label.setFont(font)


class _Podium(QWidget):
    def __init__(self, places: Places) -> None:
        super().__init__()
        self.setObjectName("recapPodium")
        self.setAccessibleName("Tournament podium")
        self.setMinimumHeight(0)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(20)
        layout.addStretch(1)
        self.steps = [_PodiumPlace(rank, places[rank - 1]) for rank in [2, 1, 3]]
        for step in self.steps:
            step.setMaximumWidth(500)
            layout.addWidget(step, 5, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 10.0, 10.0)
        painter.save()
        painter.setClipPath(clip)
        painter.fillRect(rect, QColor(THEME.surface))
        cx = rect.center().x()
        glow = QRadialGradient(QPointF(cx, rect.top()), max(1.0, rect.width() * 0.45))
        glow.setColorAt(0.0, QColor(234, 179, 8, 42))
        glow.setColorAt(0.65, QColor(234, 179, 8, 10))
        glow.setColorAt(1.0, QColor(234, 179, 8, 0))
        painter.fillRect(rect, glow)
        painter.restore()
        painter.setPen(QPen(QColor(THEME.border), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 10.0, 10.0)
        painter.end()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        height = max(0, event.size().height() - 12)
        for step in self.steps:
            step.fit(height)
        # Center the tallest stack of names and block while keeping all bases level.
        group_height = min(height, max(step._content_height() for step in self.steps))
        for step in self.steps:
            step.setFixedHeight(group_height)


class RecapContent(QWidget):
    """Keep tables below the window midpoint, with their own scrollbars."""

    def __init__(self, places: Places, tables: QWidget) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.tables = tables
        self.podium = _Podium(places)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        layout.addWidget(self.podium)
        layout.addWidget(tables, 1)

    def _fit(self) -> None:
        top = self.mapTo(self.window(), QPoint()).y()
        height = max(0, self.window().height() // 2 - top - 16)
        self.tables.setMaximumHeight(self.window().height() // 2)
        if self.podium.height() != height:
            self.podium.setFixedHeight(height)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 10.0, 10.0)
        painter.save()
        painter.setClipPath(clip)
        painter.fillRect(rect, QColor(THEME.surface))
        cx = rect.center().x()
        glow = QRadialGradient(QPointF(cx, rect.top()), max(1.0, rect.width() * 0.45))
        glow.setColorAt(0.0, QColor(234, 179, 8, 42))
        glow.setColorAt(0.65, QColor(234, 179, 8, 10))
        glow.setColorAt(1.0, QColor(234, 179, 8, 0))
        painter.fillRect(rect, glow)
        painter.restore()
        painter.setPen(QPen(QColor(THEME.border), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 10.0, 10.0)
        painter.end()

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._fit()
        super().resizeEvent(event)

    def moveEvent(self, event: QMoveEvent) -> None:
        self._fit()
        super().moveEvent(event)
