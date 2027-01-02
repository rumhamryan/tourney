"""Reusable UI chrome primitives shared across Tourney screens."""

from pathlib import Path
from typing import Literal

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from theme import THEME, propagate_font
from ui_icons import FormatIconKind, format_icon_pixmap
from ui_metrics import OPERATOR_DIALOG_SCALE

PillVariant = Literal["accent", "hold", "gold", "neutral", "danger"]

_PILL_OBJECT_NAMES: dict[PillVariant, str] = {
    "accent": "pillAccent",
    "hold": "pillHold",
    "gold": "pillGold",
    "neutral": "pillNeutral",
    "danger": "pillDanger",
}


def paint_dot_grid(
    painter: QPainter,
    rect: QRect | QRectF,
    *,
    spacing: int = 20,
    radius: float = 1.15,
) -> None:
    """Paint a subtle Felt Emerald dot-grid texture across a canvas rectangle."""
    bounds = rect.toAlignedRect() if isinstance(rect, QRectF) else rect
    left = bounds.left() - (bounds.left() % spacing)
    top = bounds.top() - (bounds.top() % spacing)
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(THEME.canvas_dot))
    y = top
    while y <= bounds.bottom():
        x = left
        while x <= bounds.right():
            painter.drawEllipse(QRectF(x - radius, y - radius, radius * 2, radius * 2))
            x += spacing
        y += spacing
    painter.restore()


def section_divider() -> QFrame:
    """Return a 1px horizontal hairline divider styled by the active theme."""
    line = QFrame()
    line.setObjectName("sectionDivider")
    line.setFrameShape(QFrame.Shape.HLine)
    return line


def keycap_badge(text: str) -> QLabel:
    """Return a compact muted keyboard-shortcut pill label (e.g. 'Ctrl+Z')."""
    label = QLabel(text)
    label.setObjectName("keycapBadge")
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    return label


class DotGridWidget(QWidget):
    """Full-bleed dark canvas painted with the Felt Emerald dot-grid texture."""

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(THEME.bg))
        paint_dot_grid(painter, self.rect())
        painter.end()


class FormatCardButton(QPushButton):
    """Tactile main-menu format card with vector icon, title, meta pill, description, and arrow."""

    _KEYBOARD_REASONS = frozenset(
        {
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        }
    )

    def __init__(
        self,
        label: str,
        icon_kind: FormatIconKind,
        *,
        meta: str = "",
        description: str = "",
    ) -> None:
        super().__init__(label)
        self._icon_kind = icon_kind
        self._meta = meta
        self._description = description
        self._scale = 1.0
        self._icon_pixmap: QPixmap = format_icon_pixmap(icon_kind, 44)
        self.setObjectName("formatCardButton")
        self.setProperty("keyboardFocus", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_scale(1.0)

    def _set_keyboard_focus(self, active: bool) -> None:
        if bool(self.property("keyboardFocus")) == active:
            return
        self.setProperty("keyboardFocus", active)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self._set_keyboard_focus(event.reason() in self._KEYBOARD_REASONS)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self._set_keyboard_focus(False)

    def apply_scale(self, scale: float) -> None:
        """Scale the framed format icon and card height proportionally."""
        self._scale = scale
        icon_px = round(44 * scale)
        self._icon_pixmap = format_icon_pixmap(self._icon_kind, icon_px)
        self.setMinimumHeight(round(92 * scale))
        self.updateGeometry()
        self.update()

    def _display_title(self) -> str:
        return self.text().replace("&&", "\x00").replace("&", "").replace("\x00", "&")

    def _meta_font(self) -> QFont:
        font = QFont(self.font())
        font.setBold(False)
        font.setPointSizeF(max(9.0, self.font().pointSizeF() * 0.72))
        return font

    def _desc_font(self) -> QFont:
        font = QFont(self.font())
        font.setBold(False)
        font.setPointSizeF(max(10.0, self.font().pointSizeF() * 0.78))
        return font

    def sizeHint(self) -> QSize:
        title_metrics = QFontMetrics(self.font())
        meta_w = (
            QFontMetrics(self._meta_font()).horizontalAdvance(self._meta) + 22 if self._meta else 0
        )
        icon_px = round(44 * self._scale)
        width = 18 + icon_px + 16 + title_metrics.horizontalAdvance(self._display_title()) + meta_w
        height = max(round(92 * self._scale), title_metrics.height() * 2 + 28)
        return QSize(width + 48, height)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter.drawControl(QStyle.ControlElement.CE_PushButtonBevel, option)
        self._paint_card_contents(painter)
        painter.end()

    def _paint_card_contents(self, painter: QPainter) -> None:
        icon_px = round(44 * self._scale)
        pad_x = round(18 * self._scale)
        painter.drawPixmap(pad_x, (self.height() - icon_px) // 2, self._icon_pixmap)

        text_x = pad_x + icon_px + round(16 * self._scale)
        text_right = self.width() - round(42 * self._scale)
        text_w = max(0, text_right - text_x)

        title_font = QFont(self.font())
        title_font.setBold(True)
        title_metrics = QFontMetrics(title_font)
        desc_font = self._desc_font()
        desc_h = QFontMetrics(desc_font).height() if self._description else 0
        gap_y = round(3 * self._scale) if self._description else 0
        top_y = (self.height() - (title_metrics.height() + gap_y + desc_h)) // 2

        title_text = title_metrics.elidedText(
            self._display_title(), Qt.TextElideMode.ElideRight, text_w
        )
        painter.setFont(title_font)
        painter.setPen(QColor(THEME.text))
        painter.drawText(
            QRect(text_x, top_y, text_w, title_metrics.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_text,
        )
        if self._meta:
            pill_x = text_x + title_metrics.horizontalAdvance(title_text) + round(10 * self._scale)
            self._paint_meta_pill(painter, pill_x, top_y, title_metrics.height(), text_right)
        if self._description:
            desc_y = top_y + title_metrics.height() + gap_y
            self._paint_description(painter, desc_font, QRect(text_x, desc_y, text_w, desc_h))

        painter.setFont(title_font)
        painter.setPen(QColor(THEME.text_dim))
        arrow_w = round(24 * self._scale)
        arrow_rect = QRect(self.width() - round(38 * self._scale), 0, arrow_w, self.height())
        painter.drawText(arrow_rect, Qt.AlignmentFlag.AlignCenter, "→")

    def _paint_description(self, painter: QPainter, font: QFont, rect: QRect) -> None:
        text = QFontMetrics(font).elidedText(
            self._description, Qt.TextElideMode.ElideRight, rect.width()
        )
        painter.setFont(font)
        painter.setPen(QColor(THEME.text_muted))
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

    def _paint_meta_pill(
        self, painter: QPainter, x: int, row_y: int, row_h: int, max_x: int
    ) -> None:
        meta_font = self._meta_font()
        metrics = QFontMetrics(meta_font)
        pill_w = metrics.horizontalAdvance(self._meta) + 14
        pill_h = metrics.height() + 4
        if x + pill_w > max_x:
            return
        pill_y = row_y + (row_h - pill_h) // 2
        rect = QRectF(float(x), float(pill_y), float(pill_w), float(pill_h))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(THEME.button_bg))
        painter.drawRoundedRect(rect, 5.0, 5.0)
        painter.setFont(meta_font)
        painter.setPen(QColor(THEME.text_dim))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._meta)


class ShortcutButton(QPushButton):
    """Secondary button with centered label and a consistently padded keycap pill on the right."""

    def __init__(self, label: str, shortcut_text: str) -> None:
        super().__init__(label)
        self._shortcut_text = shortcut_text
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _display_text(self) -> str:
        return self.text().replace("&&", "\x00").replace("&", "").replace("\x00", "&")

    def _badge_font(self) -> QFont:
        font = QFont(self.font())
        font.setPointSizeF(max(8.0, self.font().pointSizeF() * 0.60))
        return font

    def _badge_size(self) -> tuple[int, int]:
        metrics = QFontMetrics(self._badge_font())
        return metrics.horizontalAdvance(self._shortcut_text) + 10, metrics.height() + 4

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        text_w = QFontMetrics(self.font()).horizontalAdvance(self._display_text())
        badge_w, badge_h = self._badge_size()
        pad = max(8, (max(hint.height(), badge_h + 18) - badge_h) // 2)
        side_reserve = badge_w + pad + 18
        return QSize(max(hint.width(), text_w + side_reserve * 2), hint.height())

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter.drawControl(QStyle.ControlElement.CE_PushButtonBevel, option)

        label = self._display_text()
        text_w = QFontMetrics(self.font()).horizontalAdvance(label)
        badge_w, badge_h = self._badge_size()
        pad = max(6, (self.height() - badge_h) // 2)
        badge_x = self.width() - badge_w - pad

        painter.setFont(self.font())
        painter.setPen(QColor(THEME.text if self.isEnabled() else THEME.text_dim))
        text_x = (self.width() - text_w) // 2
        if text_x + text_w > badge_x - 8:
            text_x = max(12, (badge_x - 8 - text_w) // 2)
        painter.drawText(
            QRect(text_x, 0, text_w, self.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            label,
        )

        if badge_x > pad:
            rect = QRectF(float(badge_x), float(pad), float(badge_w), float(badge_h))
            painter.setBrush(QColor(THEME.surface))
            painter.setPen(QPen(QColor(THEME.border), 1.0))
            painter.drawRoundedRect(rect, 5.0, 5.0)
            painter.setFont(self._badge_font())
            painter.setPen(QColor(THEME.text_dim))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._shortcut_text)
        painter.end()


class ThemedComboBox(QComboBox):
    """QComboBox that paints a crisp vector down-chevron matching the Felt Emerald theme."""

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx = self.width() - 14.0
        cy = self.height() / 2.0
        pen = QPen(QColor(THEME.text_muted if self.isEnabled() else THEME.text_dim), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        path = QPainterPath(QPointF(cx - 4.0, cy - 2.0))
        path.lineTo(QPointF(cx, cy + 2.5))
        path.lineTo(QPointF(cx + 4.0, cy - 2.0))
        painter.drawPath(path)
        painter.end()


class PillBadge(QLabel):
    """Compact rounded status or category pill."""

    def __init__(self, text: str = "", variant: PillVariant = "neutral") -> None:
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._variant: PillVariant = variant
        self.set_variant(variant)

    def set_variant(self, variant: PillVariant) -> None:
        """Switch the pill's semantic color token and refresh QSS styling."""
        self._variant = variant
        self.setObjectName(_PILL_OBJECT_NAMES[variant])
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)


class StatChip(QFrame):
    """Compact 'Label | Value' chip for top tournament metadata strips."""

    def __init__(self, label: str, value: str = "", *, stable_sample: str = "") -> None:
        super().__init__()
        self._stable_sample = stable_sample
        self.setObjectName("statChip")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(8)
        self.caption_label = QLabel(label)
        self.caption_label.setObjectName("statChipLabel")
        self.caption_label.setTextFormat(Qt.TextFormat.PlainText)
        self.value_label = QLabel(value)
        self.value_label.setObjectName("statChipValue")
        self.value_label.setTextFormat(Qt.TextFormat.PlainText)
        if stable_sample:
            self.value_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self._update_stable_width()
        layout.addWidget(self.caption_label)
        layout.addWidget(self.value_label)

    def _update_stable_width(self) -> None:
        if not self._stable_sample:
            return
        metrics = QFontMetrics(self.value_label.font())
        width = max(
            metrics.horizontalAdvance(self._stable_sample),
            metrics.horizontalAdvance(self.value_label.text()),
        )
        self.value_label.setMinimumWidth(width + 4)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_stable_width()

    def set_value(self, value: str) -> None:
        """Update the displayed stat value."""
        self.value_label.setText(value)
        self._update_stable_width()


class SurfacePanel(QFrame):
    """Elevated rounded panel with optional header strip and body layout."""

    def __init__(self, title: str = "", *, right_text: str = "") -> None:
        super().__init__()
        self.setObjectName("surfacePanel")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.header_frame: QFrame | None = None
        self.header_layout: QHBoxLayout | None = None
        if title or right_text:
            self.header_frame = QFrame()
            self.header_frame.setObjectName("surfaceHeader")
            self.header_layout = QHBoxLayout(self.header_frame)
            self.header_layout.setContentsMargins(14, 9, 14, 9)
            self.header_layout.setSpacing(8)
            heading = QLabel(title)
            heading.setObjectName("sectionHeading")
            heading.setTextFormat(Qt.TextFormat.PlainText)
            self.header_layout.addWidget(heading)
            self.header_layout.addStretch()
            if right_text:
                secondary = QLabel(right_text)
                secondary.setObjectName("mutedLabel")
                secondary.setTextFormat(Qt.TextFormat.PlainText)
                self.header_layout.addWidget(secondary)
            root.addWidget(self.header_frame)
        self.body_layout = QVBoxLayout()
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        root.addLayout(self.body_layout, 1)


class _SyncedFileLabel(QLabel):
    """Hidden label that mirrors full file text while updating the compact header chip."""

    def __init__(self, header: "TournamentHeader") -> None:
        super().__init__("")
        self._header = header

    def setText(self, text: str) -> None:
        super().setText(text)
        self._header.set_file_display(text)


class TournamentHeader(QWidget):
    """Consolidated top bar shared across Chip Tournament and Elimination Bracket views."""

    _STACK_BREAKPOINT = 960

    def __init__(self, title: str) -> None:
        super().__init__()
        self.file_label = _SyncedFileLabel(self)
        self.file_label.hide()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        self._top_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._top_layout.setContentsMargins(0, 0, 0, 0)
        self._top_layout.setSpacing(10)
        self._top_layout.addLayout(self._build_left(title), 1)
        self._top_layout.addLayout(self._build_stats())
        root.addLayout(self._top_layout)
        root.addWidget(section_divider())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        direction = (
            QBoxLayout.Direction.TopToBottom
            if event.size().width() < self._STACK_BREAKPOINT
            else QBoxLayout.Direction.LeftToRight
        )
        if self._top_layout.direction() != direction:
            self._top_layout.setDirection(direction)

    def _build_left(self, title: str) -> QVBoxLayout:
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(6)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        self.title_label = QLabel(title)
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.primary_pill = PillBadge("", "accent")
        self.primary_pill.hide()
        self.hold_pill = PillBadge("", "hold")
        self.hold_pill.hide()
        title_row.addWidget(self.title_label)
        title_row.addWidget(self.primary_pill)
        title_row.addWidget(self.hold_pill)
        title_row.addStretch()
        left.addLayout(title_row)

        self.file_chip = QLabel("")
        self.file_chip.setObjectName("fileChip")
        self.file_chip.setTextFormat(Qt.TextFormat.PlainText)
        self.file_chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.file_chip.hide()
        left.addWidget(self.file_chip)
        return left

    def _build_stats(self) -> QHBoxLayout:
        self.stats_layout = QHBoxLayout()
        self.stats_layout.setContentsMargins(0, 0, 0, 0)
        self.stats_layout.setSpacing(8)
        self.players_chip = StatChip("Players")
        self.tables_chip = StatChip("Tables")
        self.duration_chip = StatChip("Duration", stable_sample="88:88:88")
        for chip in (self.players_chip, self.tables_chip, self.duration_chip):
            chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.stats_layout.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
        return self.stats_layout

    def set_primary_pill(self, text: str, variant: PillVariant = "accent") -> None:
        """Show or hide the format/round pill beside the page title."""
        self.primary_pill.setText(text)
        self.primary_pill.set_variant(variant)
        self.primary_pill.setVisible(bool(text))

    def set_hold_pill(self, text: str) -> None:
        """Show or hide the amber on-hold badge beside the page title."""
        self.hold_pill.setText(text)
        self.hold_pill.setVisible(bool(text))

    def set_file_display(self, raw_text: str) -> None:
        """Show a compact filename chip with the full path in its tooltip."""
        prefix = "Tournament file: "
        if raw_text.startswith(prefix):
            full_path = raw_text[len(prefix) :].strip()
            self.file_chip.setText(Path(full_path).name or full_path)
            self.file_chip.setToolTip(full_path)
            self.file_chip.show()
        elif raw_text:
            self.file_chip.setText(raw_text)
            self.file_chip.setToolTip("")
            self.file_chip.show()
        else:
            self.file_chip.hide()


class FooterToolbar(QWidget):
    """Balanced action footer with left tools, optional status legend, and right exit action."""

    _LEGEND_BREAKPOINT = 860

    def __init__(self, *, show_legend: bool = False) -> None:
        super().__init__()
        self._show_legend = show_legend
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        root.addWidget(section_divider())

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(10)
        self.left_layout = QHBoxLayout()
        self.left_layout.setContentsMargins(0, 0, 0, 0)
        self.left_layout.setSpacing(10)
        bar.addLayout(self.left_layout)
        bar.addStretch(1)

        self._legend_widget: QWidget | None = None
        if show_legend:
            self._legend_widget = self._build_legend()
            self._legend_widget.hide()
            bar.addWidget(self._legend_widget)

        self.right_layout = QHBoxLayout()
        self.right_layout.setContentsMargins(0, 0, 0, 0)
        self.right_layout.setSpacing(10)
        bar.addLayout(self.right_layout)
        root.addLayout(bar)

    def set_legend_enabled(self, enabled: bool) -> None:
        """Show or hide the optional bracket status legend regardless of window width."""
        self._show_legend = enabled
        if self._legend_widget is not None:
            self._legend_widget.setVisible(enabled and self.width() >= self._LEGEND_BREAKPOINT)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._legend_widget is not None:
            self._legend_widget.setVisible(
                self._show_legend and event.size().width() >= self._LEGEND_BREAKPOINT
            )

    @staticmethod
    def _build_legend() -> QWidget:
        container = QWidget()
        legend = QHBoxLayout(container)
        legend.setContentsMargins(0, 0, 8, 0)
        legend.setSpacing(14)
        for color, caption in (
            (THEME.accent, "In play"),
            (THEME.hold_accent, "On hold"),
            (THEME.border_strong, "Pending"),
        ):
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {color};")
            text = QLabel(caption)
            text.setObjectName("mutedLabel")
            pair = QHBoxLayout()
            pair.setContentsMargins(0, 0, 0, 0)
            pair.setSpacing(5)
            pair.addWidget(dot)
            pair.addWidget(text)
            legend.addLayout(pair)
        return container


_ACCENT_SOFT_COLOR = QColor(34, 197, 94, 31)
_ACCENT_BORDER_COLOR = QColor(34, 197, 94, 140)


class _DialogHeaderBar(QFrame):
    """Painted Match ID + green Table N pill header strip for WinnerDialog."""

    def __init__(self, match_label: str, table_text: str) -> None:
        super().__init__()
        self._match_label = match_label
        self._table_text = table_text
        self.setObjectName("dialogHeader")
        self.setFixedHeight(52)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSizeF(max(11.0, self.font().pointSizeF() * 0.62))
        metrics = QFontMetrics(font)
        painter.setFont(font)

        pill_h = float(metrics.height() + 10)
        y = (self.height() - pill_h) / 2.0
        id_w = float(metrics.horizontalAdvance(self._match_label) + 20)
        id_rect = QRectF(20.0, y, id_w, pill_h)
        painter.setBrush(QColor(THEME.button_bg))
        painter.setPen(QPen(QColor(THEME.border), 1.0))
        painter.drawRoundedRect(id_rect, 6.0, 6.0)
        painter.setPen(QColor(THEME.text))
        painter.drawText(id_rect, Qt.AlignmentFlag.AlignCenter, self._match_label)

        if self._table_text:
            self._paint_table_pill(painter, metrics, 20.0 + id_w + 10.0, y, pill_h)
        painter.end()

    def _paint_table_pill(
        self, painter: QPainter, metrics: QFontMetrics, x: float, y: float, pill_h: float
    ) -> None:
        dot_space = 14.0
        tbl_w = float(metrics.horizontalAdvance(self._table_text) + 20) + dot_space
        tbl_rect = QRectF(x, y, tbl_w, pill_h)
        painter.setBrush(_ACCENT_SOFT_COLOR)
        painter.setPen(QPen(_ACCENT_BORDER_COLOR, 1.0))
        painter.drawRoundedRect(tbl_rect, pill_h / 2.0, pill_h / 2.0)
        dot_r = 3.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(THEME.accent))
        painter.drawEllipse(QRectF(x + 11.0, y + pill_h / 2.0 - dot_r, dot_r * 2, dot_r * 2))
        painter.setPen(QColor(THEME.winner_green))
        text_rect = QRectF(x + 10.0 + dot_space, y, tbl_w - 18.0 - dot_space, pill_h)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._table_text,
        )


class _VsDivider(QWidget):
    """Subtle horizontal hairline with centered 'VS' label."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(22)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSizeF(max(9.0, self.font().pointSizeF() * 0.55))
        painter.setFont(font)
        metrics = QFontMetrics(font)
        text_w = metrics.horizontalAdvance("VS")
        mid_y = self.height() // 2
        cx = self.width() // 2
        gap = text_w // 2 + 12
        painter.setPen(QPen(QColor(THEME.border), 1.0))
        painter.drawLine(4, mid_y, max(4, cx - gap), mid_y)
        painter.drawLine(min(self.width() - 4, cx + gap), mid_y, self.width() - 4, mid_y)
        painter.setPen(QColor(THEME.text_dim))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "VS")
        painter.end()


class _WinnerChoiceButton(QPushButton):
    """Player selection card that highlights emerald on hover or keyboard Tab focus only."""

    _KEYBOARD_REASONS = frozenset(
        {
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        }
    )

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("winnerChoiceButton")
        self.setProperty("keyboardFocus", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _set_keyboard_focus(self, active: bool) -> None:
        if bool(self.property("keyboardFocus")) == active:
            return
        self.setProperty("keyboardFocus", active)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self._set_keyboard_focus(event.reason() in self._KEYBOARD_REASONS)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self._set_keyboard_focus(False)


class WinnerDialog(QDialog):
    """Shared styled winner picker with Match ID / Table pill header and two tactile cards."""

    def __init__(
        self,
        *,
        match_label: str,
        table_number: int | None,
        choices: tuple[tuple[str, int], tuple[str, int]],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.selected_player: int | None = None
        table_text = f"Table {table_number}" if table_number is not None else ""
        title_parts = ["Record Result", match_label]
        if table_text:
            title_parts.append(table_text)
        self.setWindowTitle(" · ".join(title_parts))
        self.setMinimumWidth(480)
        self.winner_buttons: list[QPushButton] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._header_bar = _DialogHeaderBar(match_label, table_text)
        root.addWidget(self._header_bar)
        self._body_layout = self._build_body(choices)
        root.addLayout(self._body_layout)
        self.setTabOrder(self.winner_buttons[0], self.winner_buttons[1])
        self._enlarge()

    def _build_body(self, choices: tuple[tuple[str, int], tuple[str, int]]) -> QVBoxLayout:
        body = QVBoxLayout()
        body.setContentsMargins(20, 16, 20, 20)
        body.setSpacing(12)
        self.prompt_label = QLabel("Select the winner.")
        self.prompt_label.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(self.prompt_label)
        first, second = choices
        first_button = self._choice_button(first[0], first[1])
        second_button = self._choice_button(second[0], second[1])
        self.winner_buttons.extend([first_button, second_button])
        body.addWidget(first_button)
        body.addWidget(_VsDivider())
        body.addWidget(second_button)
        return body

    def _choice_button(self, label: str, player_index: int) -> QPushButton:
        button = _WinnerChoiceButton()
        button.setText(
            QFontMetrics(button.font())
            .elidedText(label, Qt.TextElideMode.ElideRight, 520)
            .replace("&", "&&")
        )
        button.setAccessibleName(label)
        button.setMinimumHeight(48)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: self._choose(player_index))
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), button)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(button.click)
        return button

    def _enlarge(self) -> None:
        original = self.sizeHint().expandedTo(self.minimumSize())
        self.setMinimumSize(
            round(original.width() * OPERATOR_DIALOG_SCALE),
            round(original.height() * OPERATOR_DIALOG_SCALE),
        )
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * OPERATOR_DIALOG_SCALE)
        propagate_font(self, font)
        self._header_bar.setFont(font)
        self._header_bar.setFixedHeight(round(44 * OPERATOR_DIALOG_SCALE))
        for button in self.winner_buttons:
            button.setMinimumHeight(round(button.minimumHeight() * OPERATOR_DIALOG_SCALE))
            text = QFontMetrics(button.font()).elidedText(
                button.accessibleName(),
                Qt.TextElideMode.ElideRight,
                round(520 * OPERATOR_DIALOG_SCALE),
            )
            button.setText(text.replace("&", "&&"))

    def _choose(self, player_index: int) -> None:
        self.selected_player = player_index
        self.accept()
