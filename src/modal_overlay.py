"""In-window blurred-backdrop modal overlays shared across Tourney."""

from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QEvent, QEventLoop, QObject, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsBlurEffect,
    QGraphicsDropShadowEffect,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from theme import THEME, propagate_font
from ui_metrics import BODY_POINT_SIZE, BUTTON_HEIGHT
from ui_widgets import _VsDivider, _WinnerChoiceButton

PillTone = Literal["neutral", "accent", "hold", "danger"]
ConfirmKind = Literal["undo", "menu", "resume", "withdraw", "overwrite", "warning"]

_ACTIVE_MODALS: list["ModalOverlay"] = []

_SCRIM_COLOR = QColor(10, 13, 17, 138)
_BLUR_RADIUS = 6.0
_BLUR_SCALE = 0.5

_TONE_STYLES: dict[PillTone, tuple[QColor, QColor, str]] = {
    "neutral": (QColor(THEME.button_bg), QColor(THEME.border), THEME.text),
    "accent": (QColor(34, 197, 94, 31), QColor(34, 197, 94, 140), THEME.winner_green),
    "hold": (QColor(250, 204, 21, 33), QColor(250, 204, 21, 128), THEME.hold_accent),
    "danger": (QColor(248, 113, 113, 33), QColor(248, 113, 113, 115), THEME.forfeit_red),
}


@dataclass(frozen=True)
class HeaderPill:
    """One semantic pill drawn in a modal overlay's top header strip."""

    text: str
    tone: PillTone = "neutral"
    dot: bool = False


def active_modal() -> "ModalOverlay | None":
    """Return the topmost active in-window modal overlay, if any."""
    return _ACTIVE_MODALS[-1] if _ACTIVE_MODALS else None


def _blur_pixmap(source: QPixmap) -> QPixmap:
    if source.isNull() or source.width() <= 0 or source.height() <= 0:
        return QPixmap()
    dpr = source.devicePixelRatio()
    logical_w = max(1, round(source.width() / dpr * _BLUR_SCALE))
    logical_h = max(1, round(source.height() / dpr * _BLUR_SCALE))
    small = source.scaled(
        logical_w,
        logical_h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    small.setDevicePixelRatio(1.0)
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(small)
    blur = QGraphicsBlurEffect()
    blur.setBlurRadius(_BLUR_RADIUS)
    blur.setBlurHints(QGraphicsBlurEffect.BlurHint.PerformanceHint)
    item.setGraphicsEffect(blur)
    scene.addItem(item)
    output = QPixmap(logical_w, logical_h)
    output.fill(QColor(THEME.bg))
    painter = QPainter(output)
    scene.render(painter, QRectF(0, 0, logical_w, logical_h), QRectF(0, 0, logical_w, logical_h))
    painter.end()
    return output


class _ModalHeaderStrip(QFrame):
    """Modal header bar painting semantic pills on the left with a close button on the right."""

    def __init__(self, pills: tuple[HeaderPill, ...], on_close: object) -> None:
        super().__init__()
        self._pills = pills
        self.setObjectName("modalHeader")
        self.setFixedHeight(52)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 8, 12, 8)
        layout.addStretch(1)
        self.close_button = QToolButton()
        self.close_button.setObjectName("modalCloseButton")
        self.close_button.setText("✕")
        self.close_button.setAccessibleName("Close")
        self.close_button.setToolTip("Close (Esc)")
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        assert callable(on_close)
        self.close_button.clicked.connect(on_close)
        layout.addWidget(self.close_button)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSizeF(max(11.0, self.font().pointSizeF() * 0.78))
        metrics = QFontMetrics(font)
        painter.setFont(font)

        x = 20.0
        pill_h = float(metrics.height() + 10)
        y = (self.height() - pill_h) / 2.0
        for pill in self._pills:
            x = self._draw_pill(painter, metrics, pill, x, y, pill_h) + 8.0
        painter.end()

    @staticmethod
    def _draw_pill(
        painter: QPainter,
        metrics: QFontMetrics,
        pill: HeaderPill,
        x: float,
        y: float,
        pill_h: float,
    ) -> float:
        fill, border, fg = _TONE_STYLES[pill.tone]
        dot_space = 14.0 if pill.dot else 0.0
        pill_w = float(metrics.horizontalAdvance(pill.text) + 20) + dot_space
        radius = pill_h / 2.0 if pill.tone != "neutral" else 6.0
        rect = QRectF(x, y, pill_w, pill_h)
        painter.setBrush(fill)
        painter.setPen(QPen(border, 1.0))
        painter.drawRoundedRect(rect, radius, radius)
        if pill.dot:
            dot_r = 3.5
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(THEME.accent if pill.tone == "accent" else fg))
            painter.drawEllipse(QRectF(x + 11.0, y + pill_h / 2.0 - dot_r, dot_r * 2, dot_r * 2))
            painter.setPen(QColor(fg))
            text_rect = QRectF(x + 10.0 + dot_space, y, pill_w - 18.0 - dot_space, pill_h)
            painter.drawText(
                text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, pill.text
            )
        else:
            painter.setPen(QColor(fg))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, pill.text)
        return x + pill_w


class ModalOverlay(QWidget):
    """In-window blurred-backdrop modal overlay that never spawns an OS pop-up window."""

    def __init__(
        self,
        parent: QWidget,
        *,
        pills: tuple[HeaderPill, ...],
        card_min_width: int = 480,
        card_max_width: int = 680,
    ) -> None:
        host = parent.window() if parent is not None else parent
        super().__init__(host)
        self._host = host
        self._result = int(QDialog.DialogCode.Rejected)
        self._loop: QEventLoop | None = None
        self._previous_focus: QWidget | None = None
        self._blurred = QPixmap()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.hide()
        self._build_shell(pills, card_min_width, card_max_width)

    def _build_shell(
        self, pills: tuple[HeaderPill, ...], card_min_width: int, card_max_width: int
    ) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)

        self.card = QFrame(self)
        self.card.setObjectName("modalCard")
        self.card.setMinimumWidth(card_min_width)
        self.card.setMaximumWidth(card_max_width)
        self.card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(48)
        shadow.setOffset(0, 14)
        shadow.setColor(QColor(0, 0, 0, 175))
        self.card.setGraphicsEffect(shadow)

        card_root = QVBoxLayout(self.card)
        card_root.setContentsMargins(0, 0, 0, 0)
        card_root.setSpacing(0)
        self.header_bar = _ModalHeaderStrip(pills, self.reject)
        card_root.addWidget(self.header_bar)

        self.body_layout = QVBoxLayout()
        self.body_layout.setContentsMargins(24, 20, 24, 22)
        self.body_layout.setSpacing(14)
        card_root.addLayout(self.body_layout)

        row.addWidget(self.card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

    def _capture_backdrop(self) -> None:
        if self._host is None or self._host.width() <= 0 or self._host.height() <= 0:
            self._blurred = QPixmap()
            return
        was_visible = self.isVisible()
        if was_visible:
            self.hide()
        snapshot = self._host.grab()
        if was_visible:
            self.show()
        self._blurred = _blur_pixmap(snapshot)

    def _fit_to_host(self) -> None:
        if self._host is None:
            return
        self.setGeometry(self._host.rect())
        max_w = max(320, self._host.width() - 48)
        self.card.setMinimumWidth(min(self.card.minimumWidth(), max_w))
        self.card.setMaximumWidth(min(self.card.maximumWidth(), max_w))

    def _initial_focus_widget(self) -> QWidget | None:
        return self

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        if not self._blurred.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(self.rect(), self._blurred)
        painter.fillRect(self.rect(), _SCRIM_COLOR)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self.card.geometry().contains(event.position().toPoint()):
            self.reject()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusNextPrevChild(self, next_child: bool) -> bool:
        focusable = [
            child
            for child in self.card.findChildren(QWidget)
            if child.isVisible()
            and child.isEnabled()
            and bool(child.focusPolicy() & Qt.FocusPolicy.TabFocus)
        ]
        if not focusable:
            return False
        current = self.focusWidget()
        if current in focusable:
            step = 1 if next_child else -1
            target = focusable[(focusable.index(current) + step) % len(focusable)]
        else:
            target = focusable[0] if next_child else focusable[-1]
        target.setFocus(
            Qt.FocusReason.TabFocusReason if next_child else Qt.FocusReason.BacktabFocusReason
        )
        return True

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._host and event.type() == QEvent.Type.Resize and self.isVisible():
            self._fit_to_host()
            self._capture_backdrop()
            self.update()
        return super().eventFilter(watched, event)

    def result(self) -> int:
        """Return QDialog.DialogCode.Accepted or Rejected."""
        return self._result

    def done(self, code: int) -> None:
        """Finish the modal overlay with the supplied dialog code."""
        self._result = code
        self.hide()
        if self._loop is not None and self._loop.isRunning():
            self._loop.exit(code)

    def accept(self) -> None:
        """Accept and close the modal overlay."""
        self.done(int(QDialog.DialogCode.Accepted))

    def reject(self) -> None:
        """Cancel and close the modal overlay."""
        self.done(int(QDialog.DialogCode.Rejected))

    def open_overlay(self) -> None:
        """Show the modal over the host window without running a nested loop (used in tests)."""
        if self._host is not None:
            self._previous_focus = self._host.focusWidget()
            self._host.installEventFilter(self)
            self._fit_to_host()
            self._capture_backdrop()
        self.show()
        self.raise_()
        target = self._initial_focus_widget()
        if target is not None:
            target.setFocus(Qt.FocusReason.OtherFocusReason)

    def exec(self) -> int:
        """Display the blurred overlay synchronously until accepted or dismissed."""
        self._result = int(QDialog.DialogCode.Rejected)
        _ACTIVE_MODALS.append(self)
        loop = QEventLoop(self)
        self._loop = loop
        try:
            self.open_overlay()
            loop.exec()
        finally:
            self._loop = None
            if self in _ACTIVE_MODALS:
                _ACTIVE_MODALS.remove(self)
            if self._host is not None:
                self._host.removeEventFilter(self)
            self.hide()
            if self._previous_focus is not None and self._previous_focus.isVisible():
                self._previous_focus.setFocus(Qt.FocusReason.OtherFocusReason)
        return self._result


class WinnerOverlay(ModalOverlay):
    """In-window blurred winner picker with Match ID / Table pills and two player cards."""

    def __init__(
        self,
        *,
        match_label: str,
        table_number: int | None,
        choices: tuple[tuple[str, int], tuple[str, int]],
        parent: QWidget,
    ) -> None:
        self.selected_player: int | None = None
        table_text = f"Table {table_number}" if table_number is not None else ""
        pills: list[HeaderPill] = [HeaderPill(match_label, "neutral")]
        if table_text:
            pills.append(HeaderPill(table_text, "accent", dot=True))
        super().__init__(parent, pills=tuple(pills), card_min_width=540, card_max_width=640)
        title_parts = ["Record Result", match_label]
        if table_text:
            title_parts.append(table_text)
        self.setWindowTitle(" · ".join(title_parts))
        self.winner_buttons: list[QPushButton] = []
        self._build_body(choices)
        self._apply_operator_scale()

    def _build_body(self, choices: tuple[tuple[str, int], tuple[str, int]]) -> None:
        self.prompt_label = QLabel("Select the winner.")
        self.prompt_label.setTextFormat(Qt.TextFormat.PlainText)
        self.body_layout.addWidget(self.prompt_label)
        first, second = choices
        first_button = self._choice_button(first[0], first[1])
        second_button = self._choice_button(second[0], second[1])
        self.winner_buttons.extend([first_button, second_button])
        self.body_layout.addWidget(first_button)
        self.body_layout.addWidget(_VsDivider())
        self.body_layout.addWidget(second_button)
        self.setTabOrder(first_button, second_button)

    def _choice_button(self, label: str, player_index: int) -> QPushButton:
        button = _WinnerChoiceButton()
        button.setAccessibleName(label)
        button.setMinimumHeight(72)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: self._choose(player_index))
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), button)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(button.click)
        return button

    def _apply_operator_scale(self) -> None:
        base_pt = self._host.font().pointSizeF() if self._host is not None else BODY_POINT_SIZE
        point_size = max(16.0, base_pt * 1.25)
        font = QFont(self.font())
        font.setPointSizeF(point_size)
        propagate_font(self.card, font)
        prompt_font = QFont(font)
        prompt_font.setBold(True)
        self.prompt_label.setFont(prompt_font)
        self.header_bar.setFont(font)
        for button in self.winner_buttons:
            btn_font = QFont(font)
            btn_font.setBold(True)
            button.setFont(btn_font)
            text = QFontMetrics(btn_font).elidedText(
                button.accessibleName(), Qt.TextElideMode.ElideRight, 520
            )
            button.setText(text.replace("&", "&&"))

    def _initial_focus_widget(self) -> QWidget | None:
        return self.winner_buttons[0] if self.winner_buttons else self

    def _choose(self, player_index: int) -> None:
        self.selected_player = player_index
        self.accept()


def _header_pills_for_confirm(kind: ConfirmKind, *, table_tag: str = "") -> tuple[HeaderPill, ...]:
    pills: dict[ConfirmKind, HeaderPill] = {
        "undo": HeaderPill("↶ Undo", "hold"),
        "menu": HeaderPill("Main Menu", "neutral"),
        "resume": HeaderPill("Resume", "accent", dot=True),
        "withdraw": HeaderPill("Withdraw", "danger"),
        "overwrite": HeaderPill("Replace File", "hold"),
        "warning": HeaderPill("Warning", "danger"),
    }
    first = pills[kind]
    if table_tag:
        return (first, HeaderPill(table_tag, "neutral"))
    return (first,)


def _confirm_button_object_name(kind: ConfirmKind) -> str:
    if kind == "resume":
        return "primaryButton"
    if kind == "withdraw":
        return "dangerButton"
    if kind in {"undo", "overwrite"}:
        return "amberButton"
    return ""


@dataclass(frozen=True)
class ConfirmSpec:
    """Content and semantic styling configuration for a ConfirmOverlay."""

    title: str
    text: str
    kind: ConfirmKind
    confirm_label: str | None = None
    callout: str = ""
    table_tag: str = ""


class ConfirmOverlay(ModalOverlay):
    """In-window blurred confirmation or warning modal matching the Pick Winner anatomy."""

    def __init__(self, spec: ConfirmSpec, parent: QWidget) -> None:
        super().__init__(
            parent,
            pills=_header_pills_for_confirm(spec.kind, table_tag=spec.table_tag),
            card_min_width=460,
            card_max_width=620,
        )
        self.setWindowTitle(spec.title)
        self._kind = spec.kind
        self._standard_buttons: dict[QMessageBox.StandardButton, QPushButton] = {}
        self._clicked_button: QPushButton | None = None
        self._default_button: QPushButton | None = None
        self._build_content(spec.title, spec.text, callout=spec.callout)
        self._build_footer(spec.kind, confirm_label=spec.confirm_label)
        self._apply_scale()

    def _build_content(self, title: str, text: str, *, callout: str) -> None:
        self.heading_label = QLabel(title)
        self.heading_label.setTextFormat(Qt.TextFormat.PlainText)
        self.heading_label.setWordWrap(True)
        self.body_layout.addWidget(self.heading_label)

        paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
        if self._kind == "withdraw" and len(paragraphs) > 1:
            self.message_label = self._body_label(paragraphs[0])
            self.body_layout.addWidget(self.message_label)
            self.body_layout.addWidget(self._build_impact_box(paragraphs[1:]))
        else:
            self.message_label = self._body_label(text)
            self.body_layout.addWidget(self.message_label)

        if callout:
            self.body_layout.addWidget(self._build_amber_callout(callout))

    @staticmethod
    def _body_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("subtitleLabel")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        return label

    @staticmethod
    def _build_impact_box(lines: list[str]) -> QFrame:
        box = QFrame()
        box.setObjectName("modalImpactBox")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        for line in lines:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            bullet = QLabel("•")
            bullet.setStyleSheet(f"color: {THEME.forfeit_red}; background: transparent;")
            bullet.setAlignment(Qt.AlignmentFlag.AlignTop)
            bullet.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            text_label = QLabel(line)
            text_label.setObjectName("subtitleLabel")
            text_label.setTextFormat(Qt.TextFormat.PlainText)
            text_label.setWordWrap(True)
            row.addWidget(bullet)
            row.addWidget(text_label, 1)
            layout.addLayout(row)
        return box

    @staticmethod
    def _build_amber_callout(text: str) -> QFrame:
        box = QFrame()
        box.setObjectName("modalCalloutAmber")
        layout = QHBoxLayout(box)
        layout.setContentsMargins(14, 10, 14, 10)
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setStyleSheet(f"color: {THEME.hold_accent}; background: transparent;")
        layout.addWidget(label)
        return box

    def _build_footer(self, kind: ConfirmKind, *, confirm_label: str | None) -> None:
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 6, 0, 0)
        footer.setSpacing(10)
        footer.addStretch(1)
        if kind == "warning":
            ok_btn = self._make_action_button("OK", QMessageBox.StandardButton.Ok)
            footer.addWidget(ok_btn)
            self._default_button = ok_btn
        else:
            cancel_btn = self._make_action_button(
                "Cancel", QMessageBox.StandardButton.No, object_name="ghostButton"
            )
            default_labels = {
                "undo": "Undo Action",
                "menu": "Return to Menu",
                "resume": "Resume",
                "withdraw": "Withdraw",
                "overwrite": "Replace",
            }
            label = (confirm_label or default_labels[kind]).replace("&", "&&")
            confirm_btn = self._make_action_button(
                label,
                QMessageBox.StandardButton.Yes,
                object_name=_confirm_button_object_name(kind),
            )
            footer.addWidget(cancel_btn)
            footer.addWidget(confirm_btn)
            self._default_button = cancel_btn
        self.body_layout.addLayout(footer)
        if kind != "warning":
            self.setTabOrder(cancel_btn, confirm_btn)

    def _make_action_button(
        self,
        label: str,
        code: QMessageBox.StandardButton,
        *,
        object_name: str = "",
    ) -> QPushButton:
        button = QPushButton(label)
        if object_name:
            button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: self._activate(button, code))
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), button)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(button.click)
        self._standard_buttons[code] = button
        return button

    def _apply_scale(self) -> None:
        base_pt = self._host.font().pointSizeF() if self._host is not None else BODY_POINT_SIZE
        point_size = max(13.0, base_pt)
        font = QFont(self.font())
        font.setPointSizeF(point_size)
        propagate_font(self.card, font)
        heading_font = QFont(font)
        heading_font.setPointSizeF(point_size * 1.18)
        heading_font.setBold(True)
        self.heading_label.setFont(heading_font)
        self.header_bar.setFont(font)
        btn_h = max(44, round(BUTTON_HEIGHT * 0.72))
        for button in self._standard_buttons.values():
            button.setMinimumHeight(btn_h)

    def _initial_focus_widget(self) -> QWidget | None:
        return self._default_button or self

    def _activate(self, button: QPushButton, code: QMessageBox.StandardButton) -> None:
        self._clicked_button = button
        if code in {QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Ok}:
            self.accept()
        else:
            self.reject()

    def button(self, which: QMessageBox.StandardButton) -> QPushButton | None:
        """Return the action button for the requested QMessageBox standard role."""
        return self._standard_buttons.get(which)

    def buttons(self) -> list[QPushButton]:
        """Return all footer action buttons."""
        return list(self._standard_buttons.values())

    def defaultButton(self) -> QPushButton | None:
        """Return the safe default button focused when the modal opens."""
        return self._default_button

    def clickedButton(self) -> QPushButton | None:
        """Return whichever button dismissed the overlay, if any."""
        return self._clicked_button

    def standardButton(self, button: QPushButton) -> QMessageBox.StandardButton:
        """Map a clicked footer button back to its QMessageBox.StandardButton value."""
        for code, candidate in self._standard_buttons.items():
            if candidate is button:
                return code
        return QMessageBox.StandardButton.No
