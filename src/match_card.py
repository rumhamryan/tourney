"""Shared match card widget used across chip and elimination tournament views."""

from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from chip_recap import _winner_green
from theme import THEME
from tournament_state import _timer_text
from ui_metrics import BODY_POINT_SIZE, CARD_HEIGHT, CARD_WIDTH

HOLD_YELLOW = "#facc15"
HOLD_WHITE = "#ffffff"
HOLD_BLINK_MS = 800
_LIGHT_BACKGROUND_THRESHOLD = 128
_CARD_RADIUS = 10.0
_ACCENT_BAR_WIDTH = 4.0

BadgeKind = Literal["default", "active", "hold"]


def forfeit_red(background: QColor) -> str:
    """Return a readable red foreground hex color for forfeited player names."""
    return "#dc2626" if background.lightness() >= _LIGHT_BACKGROUND_THRESHOLD else "#f87171"


def muted_text(background: QColor) -> str:
    """Return a muted grey foreground hex color for finished or inactive card contents."""
    return "#6b7280" if background.lightness() >= _LIGHT_BACKGROUND_THRESHOLD else THEME.text_dim


def card_label(text: str, *, bold: bool = False) -> QLabel:
    """Create a plain-text, click-through label for card and view text."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    font = QFont(label.font())
    font.setBold(bold)
    label.setFont(font)
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    return label


def configure_keyboard_button(button: QPushButton) -> None:
    """Allow Return and Enter to activate a focused push button."""
    button.setAutoDefault(False)
    for key in [Qt.Key.Key_Return, Qt.Key.Key_Enter]:
        shortcut = QShortcut(QKeySequence(key), button)
        shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        shortcut.activated.connect(button.click)


class ElidedLabel(QLabel):
    """Single-line plain-text label that elides on the right to fit its width."""

    def __init__(self, text: str, *, bold: bool = False) -> None:
        super().__init__(text)
        self.full_text = text
        self.setTextFormat(Qt.TextFormat.PlainText)
        font = QFont(self.font())
        font.setBold(bold)
        self.setFont(font)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def _update_elision(self) -> None:
        if self.width() > 0:
            self.setText(
                self.fontMetrics().elidedText(
                    self.full_text, Qt.TextElideMode.ElideRight, self.width()
                )
            )

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_elision()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_elision()


@dataclass(frozen=True)
class MatchCardSlot:
    """One participant line displayed in the center of a match card."""

    text: str
    winner: bool = False
    forfeited: bool = False


@dataclass(frozen=True)
class MatchCardData:
    """Content and interaction state rendered by a shared MatchCard."""

    identifier: str
    players: tuple[MatchCardSlot, MatchCardSlot]
    badge: str = ""
    badge_kind: BadgeKind = "default"
    center_message: str | None = None
    accessible_status: str = ""
    started_at_ms: int | None = None
    finished_at_ms: int | None = None
    clickable: bool = False
    muted: bool = False
    finalized: bool = False
    held_players: tuple[int, ...] = ()


class MatchCard(QPushButton):
    """Unified match card shared by chip, single-elimination, and double-elimination views."""

    def __init__(
        self,
        data: MatchCardData,
        parent: QWidget | None = None,
        *,
        palette: QPalette | None = None,
    ) -> None:
        super().__init__(parent)
        if palette is not None:
            self.setPalette(palette)
        configure_keyboard_button(self)
        self.identifier = data.identifier
        self.badge_kind = data.badge_kind
        self.clickable = data.clickable
        self.muted = data.muted
        self.finalized = data.finalized
        self.held_players = data.held_players
        self._started_at_ms = data.started_at_ms
        self._finished_at_ms = data.finished_at_ms
        self._accent_color = self._resolve_accent_color(data)
        self._apply_stylesheet(data)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 8)
        layout.setSpacing(2)
        layout.addLayout(self._build_header(data))
        self.message_label: QLabel | None = None
        self.vs_label: QLabel | None = None
        self.player_labels = self._build_center(data, layout)
        self._build_footer(layout)
        self.set_interactive(data.clickable)
        self._set_accessible_name(data)

    @staticmethod
    def _resolve_accent_color(data: MatchCardData) -> str | None:
        if data.badge_kind == "active":
            return THEME.accent
        if data.badge_kind == "hold":
            return THEME.hold_accent
        return None

    def _card_surface_colors(self, data: MatchCardData) -> tuple[str, str, str]:
        if data.badge_kind == "active":
            return THEME.active_bg, THEME.active_hover, THEME.accent_border
        if data.badge_kind == "hold":
            return THEME.hold_bg, THEME.hold_hover, THEME.hold_border
        if data.finalized:
            return THEME.card_final, THEME.card_final, THEME.border
        return THEME.card, THEME.card_hover, THEME.border

    def _apply_stylesheet(self, data: MatchCardData) -> None:
        bg, hover_bg, border = self._card_surface_colors(data)
        grey = muted_text(self.palette().base().color())
        text_color = grey if data.muted else THEME.text
        style = (
            f"QPushButton {{ background-color: {bg}; border: 1px solid {border};"
            f" border-radius: {int(_CARD_RADIUS)}px; padding: 0px; }}"
            f"QPushButton:hover:enabled {{ background-color: {hover_bg};"
            f" border-color: {self._accent_color or THEME.border_strong}; }}"
            f"QPushButton:focus {{ border: 2px solid {THEME.accent}; }}"
            f"QLabel, QLabel:disabled {{ color: {text_color}; background: transparent; }}"
        )
        self.setStyleSheet(style)

    def _badge_stylesheet(self, kind: BadgeKind, *, text_color: str) -> str:
        if kind == "active":
            return (
                f"color: {text_color}; background-color: {THEME.accent_soft};"
                f" border: 1px solid {THEME.accent_border}; border-radius: 9px;"
                " padding: 1px 8px;"
            )
        if kind == "hold":
            return (
                f"color: {text_color}; background-color: {THEME.hold_soft};"
                f" border: 1px solid {THEME.hold_border}; border-radius: 9px;"
                " padding: 1px 8px;"
            )
        return (
            f"color: {text_color}; background-color: {THEME.button_bg};"
            f" border: 1px solid {THEME.border}; border-radius: 9px;"
            " padding: 1px 8px;"
        )

    def _build_header(self, data: MatchCardData) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        self.identifier_label = card_label(data.identifier, bold=True)
        id_color = THEME.text_dim if data.finalized else THEME.text_muted
        self.identifier_label.setStyleSheet(
            f"color: {id_color}; background: transparent; border: 1px solid transparent;"
            " padding: 1px 0px;"
        )
        header.addWidget(self.identifier_label)
        header.addStretch()
        self.badge_label = card_label(data.badge, bold=True)
        if data.badge:
            if data.badge_kind == "active":
                badge_color = _winner_green(self.palette().base().color())
            elif data.badge_kind == "hold":
                badge_color = HOLD_YELLOW
            else:
                badge_color = THEME.text_dim if data.finalized else THEME.text_muted
            self.badge_label.setStyleSheet(
                self._badge_stylesheet(data.badge_kind, text_color=badge_color)
            )
        header.addWidget(self.badge_label)
        return header

    def _build_center(self, data: MatchCardData, layout: QVBoxLayout) -> list[ElidedLabel]:
        if data.center_message is not None:
            message = card_label(data.center_message)
            message.setAlignment(Qt.AlignmentFlag.AlignCenter)
            message.setWordWrap(True)
            message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            self.message_label = message
            layout.addWidget(message, 1)
            return []
        base = self.palette().base().color()
        green = _winner_green(base)
        red = forfeit_red(base)
        labels: list[ElidedLabel] = []
        for index, slot in enumerate(data.players):
            label = ElidedLabel(slot.text, bold=slot.winner)
            label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            if slot.winner:
                label.setStyleSheet(f"color: {green}; background: transparent;")
            elif slot.forfeited:
                label.setStyleSheet(f"color: {red}; background: transparent;")
            labels.append(label)
            layout.addWidget(label)
            if index == 0:
                vs = card_label("vs")
                vs.setAlignment(Qt.AlignmentFlag.AlignCenter)
                vs.setStyleSheet(f"color: {THEME.text_dim}; background: transparent;")
                self.vs_label = vs
                layout.addWidget(vs)
        return labels

    def _build_footer(self, layout: QVBoxLayout) -> None:
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addStretch()
        self.timer_label = card_label("")
        self.timer_label.setStyleSheet(f"color: {THEME.text_muted}; background: transparent;")
        footer.addWidget(self.timer_label, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(footer)
        self.refresh_timer()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._accent_color is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
            _CARD_RADIUS,
            _CARD_RADIUS,
        )
        painter.setClipPath(clip)
        painter.fillRect(
            QRectF(0.0, 0.0, _ACCENT_BAR_WIDTH, float(self.height())),
            QColor(self._accent_color),
        )
        painter.end()

    def _set_accessible_name(self, data: MatchCardData) -> None:
        parts = [data.identifier]
        if data.badge:
            parts.append(data.badge)
        if self.message_label is not None:
            parts.append(self.message_label.text())
        else:
            parts.append(" versus ".join(label.full_text for label in self.player_labels))
        if data.accessible_status:
            parts.append(data.accessible_status)
        self.setAccessibleName(", ".join(parts))

    def set_interactive(self, enabled: bool) -> None:
        """Enable or disable click interaction while updating the hover cursor."""
        self.setEnabled(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)

    def set_hold_highlight(self, *, yellow: bool) -> None:
        """Toggle the blinking highlight color on held match cards."""
        if self.held_players:
            color = HOLD_YELLOW if yellow else HOLD_WHITE
            self.badge_label.setStyleSheet(self._badge_stylesheet("hold", text_color=color))

    def refresh_timer(self) -> None:
        """Refresh the elapsed or frozen timer text."""
        self.timer_label.setText(
            _timer_text(self._started_at_ms, self._finished_at_ms)
            if self._started_at_ms is not None
            else ""
        )

    def apply_scale(
        self, scale: float, *, fixed_width: bool = False, card_width: int = CARD_WIDTH
    ) -> None:
        """Size the card and all child labels for the requested UI scale."""
        width = round(card_width * scale)
        height = round(CARD_HEIGHT * scale)
        if fixed_width:
            self.setFixedSize(width, height)
        else:
            self.setMinimumWidth(width)
            self.setFixedHeight(height)
        for label in self.findChildren(QLabel):
            label_font = QFont(label.font())
            if label in (
                self.vs_label,
                self.identifier_label,
                self.badge_label,
                self.timer_label,
                self.message_label,
            ):
                label_font.setPointSizeF(14.0 * scale)
            else:
                label_font.setPointSizeF(BODY_POINT_SIZE * scale)
            label.setFont(label_font)

    def slot_center_y(self, slot: int) -> float:
        """Return the vertical center of a player slot in card-local coordinates."""
        if slot < len(self.player_labels):
            return float(self.player_labels[slot].geometry().center().y())
        return float(self.rect().center().y())
