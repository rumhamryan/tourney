"""Centralized Felt Emerald dark theme tokens, palette, and QSS for Tourney."""

from dataclasses import dataclass

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QTreeWidget,
    QWidget,
)


@dataclass(frozen=True)
class ThemePalette:
    """Color tokens driving QPalette, QSS, cards, and custom painters."""

    bg: str
    chrome: str
    surface: str
    surface_alt: str
    card: str
    card_hover: str
    card_final: str
    active_bg: str
    active_hover: str
    hold_bg: str
    hold_hover: str
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_dim: str
    accent: str
    accent_strong: str
    accent_hover: str
    accent_border: str
    accent_soft: str
    winner_green: str
    forfeit_red: str
    danger_strong: str
    danger_hover: str
    danger_soft: str
    danger_border: str
    hold_accent: str
    hold_border: str
    hold_soft: str
    gold: str
    gold_soft: str
    gold_border: str
    button_bg: str
    button_hover: str
    button_pressed: str
    connector_active: str
    connector_pending: str
    connector_final: str
    canvas_dot: str


THEME = ThemePalette(
    bg="#111418",
    chrome="#0d1014",
    surface="#181c22",
    surface_alt="#1f252e",
    card="#191e25",
    card_hover="#212832",
    card_final="#14181d",
    active_bg="#14221c",
    active_hover="#1a2e25",
    hold_bg="#231f14",
    hold_hover="#2e2819",
    border="#28303b",
    border_strong="#394454",
    text="#f1f5f9",
    text_muted="#94a3b8",
    text_dim="#64748b",
    accent="#22c55e",
    accent_strong="#16a34a",
    accent_hover="#1db954",
    accent_border="rgba(34, 197, 94, 0.55)",
    accent_soft="rgba(34, 197, 94, 0.12)",
    winner_green="#4ade80",
    forfeit_red="#f87171",
    danger_strong="#dc2626",
    danger_hover="#ef4444",
    danger_soft="rgba(248, 113, 113, 0.13)",
    danger_border="rgba(248, 113, 113, 0.45)",
    hold_accent="#facc15",
    hold_border="rgba(250, 204, 21, 0.50)",
    hold_soft="rgba(250, 204, 21, 0.13)",
    gold="#eab308",
    gold_soft="rgba(234, 179, 8, 0.14)",
    gold_border="rgba(234, 179, 8, 0.35)",
    button_bg="#222933",
    button_hover="#2b3440",
    button_pressed="#1a2029",
    connector_active="#22c55e",
    connector_pending="#394454",
    connector_final="#252d38",
    canvas_dot="#1f252e",
)


def build_qpalette(theme: ThemePalette = THEME) -> QPalette:
    """Build a coherent Qt palette matching the Felt Emerald dark tokens."""
    palette = QPalette()
    roles = (
        (QPalette.ColorRole.Window, QColor(theme.bg)),
        (QPalette.ColorRole.WindowText, QColor(theme.text)),
        (QPalette.ColorRole.Base, QColor(theme.surface)),
        (QPalette.ColorRole.AlternateBase, QColor(theme.surface_alt)),
        (QPalette.ColorRole.ToolTipBase, QColor(theme.surface)),
        (QPalette.ColorRole.ToolTipText, QColor(theme.text)),
        (QPalette.ColorRole.Text, QColor(theme.text)),
        (QPalette.ColorRole.PlaceholderText, QColor(theme.text_dim)),
        (QPalette.ColorRole.Button, QColor(theme.button_bg)),
        (QPalette.ColorRole.ButtonText, QColor(theme.text)),
        (QPalette.ColorRole.Mid, QColor(theme.border_strong)),
        (QPalette.ColorRole.Dark, QColor(theme.border)),
        (QPalette.ColorRole.Highlight, QColor(theme.accent_strong)),
        (QPalette.ColorRole.HighlightedText, QColor("#ffffff")),
    )
    for role, color in roles:
        palette.setColor(role, color)
    dim = QColor(theme.text_dim)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, dim)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, dim)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, dim)
    return palette


def _base_and_button_rules(t: ThemePalette) -> str:
    return f"""
QDialog, QWidget#mainPage {{
    background-color: {t.bg};
    color: {t.text};
}}
QWidget {{
    color: {t.text};
}}
QLabel {{
    color: {t.text};
    background-color: transparent;
}}
QPushButton {{
    background-color: {t.button_bg};
    color: {t.text};
    border: 1px solid {t.border};
    border-radius: 8px;
    padding: 6px 16px;
}}
QPushButton:hover {{
    background-color: {t.button_hover};
    border-color: {t.border_strong};
}}
QPushButton:pressed {{
    background-color: {t.button_pressed};
}}
QPushButton:focus {{
    border: 2px solid {t.accent};
}}
QPushButton:disabled {{
    background-color: {t.surface};
    color: {t.text_dim};
    border-color: {t.border};
}}
QPushButton#primaryButton {{
    background-color: {t.accent_strong};
    color: #ffffff;
    border: 1px solid {t.accent};
    font-weight: 600;
}}
QPushButton#primaryButton:hover {{
    background-color: {t.accent_hover};
    border-color: {t.accent};
}}
QPushButton#primaryButton:disabled {{
    background-color: {t.surface};
    color: {t.text_dim};
    border-color: {t.border};
}}
QPushButton#ghostButton {{
    background-color: transparent;
    color: {t.text_muted};
    border: 1px solid {t.border};
}}
QPushButton#ghostButton:hover {{
    background-color: {t.button_bg};
    color: {t.text};
    border-color: {t.border_strong};
}}
QPushButton#dangerGhostButton {{
    background-color: transparent;
    color: {t.forfeit_red};
    border: 1px solid {t.border};
}}
QPushButton#dangerGhostButton:hover {{
    background-color: {t.danger_soft};
    border-color: {t.forfeit_red};
}}
QPushButton#dangerGhostButton:disabled {{
    color: {t.text_dim};
    border-color: {t.border};
    background-color: transparent;
}}
QPushButton#dangerButton {{
    background-color: {t.danger_strong};
    color: #ffffff;
    border: 1px solid {t.forfeit_red};
    font-weight: 600;
}}
QPushButton#dangerButton:hover {{
    background-color: {t.danger_hover};
    border-color: {t.forfeit_red};
}}
QPushButton#amberButton {{
    background-color: {t.hold_soft};
    color: {t.hold_accent};
    border: 1px solid {t.hold_border};
    font-weight: 600;
}}
QPushButton#amberButton:hover {{
    background-color: rgba(250, 204, 21, 0.24);
    border-color: {t.hold_accent};
}}
QFrame#modalCard {{
    background-color: {t.surface};
    border: 1px solid {t.border_strong};
    border-radius: 14px;
}}
QFrame#modalHeader {{
    background-color: {t.surface_alt};
    border: none;
    border-bottom: 1px solid {t.border};
    border-top-left-radius: 13px;
    border-top-right-radius: 13px;
}}
QToolButton#modalCloseButton {{
    background-color: transparent;
    color: {t.text_muted};
    border: none;
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: 600;
}}
QToolButton#modalCloseButton:hover {{
    background-color: {t.button_bg};
    color: {t.text};
}}
QFrame#modalImpactBox {{
    background-color: {t.bg};
    border: 1px solid {t.border};
    border-radius: 10px;
}}
QFrame#modalCalloutAmber {{
    background-color: {t.hold_bg};
    border: 1px solid {t.hold_border};
    border-radius: 8px;
}}
QPushButton#formatCardButton,
QPushButton#formatCardButton:focus {{
    background-color: {t.surface};
    color: {t.text};
    border: 1px solid {t.border};
    border-radius: 12px;
    padding: 0px;
}}
QPushButton#formatCardButton:hover {{
    background-color: {t.surface_alt};
    border: 1px solid {t.accent};
}}
QPushButton#formatCardButton[keyboardFocus="true"] {{
    background-color: {t.surface_alt};
    border: 2px solid {t.accent};
}}
QPushButton#winnerChoiceButton,
QPushButton#winnerChoiceButton:focus {{
    background-color: {t.card};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 10px;
    padding: 12px 20px;
}}
QPushButton#winnerChoiceButton:hover {{
    background-color: {t.active_bg};
    border: 1px solid {t.accent};
}}
QPushButton#winnerChoiceButton[keyboardFocus="true"] {{
    background-color: {t.active_bg};
    border: 2px solid {t.accent};
}}
QPushButton#zoomBadge {{
    background-color: {t.surface};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 8px;
    padding: 6px 12px;
}}
QPushButton#zoomBadge:hover {{
    background-color: {t.button_hover};
    border-color: {t.border_strong};
}}
QPushButton#completedToggle {{
    background: transparent;
    border: none;
    color: {t.text};
    text-align: left;
    padding: 4px 2px;
}}
QPushButton#completedToggle:hover {{
    color: {t.accent};
}}
"""


def _surface_and_label_rules(t: ThemePalette) -> str:
    return f"""
QFrame#surfacePanel {{
    background-color: {t.surface};
    border: 1px solid {t.border};
    border-radius: 10px;
}}
QFrame#surfaceHeader {{
    background-color: {t.surface_alt};
    border: none;
    border-bottom: 1px solid {t.border};
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
}}
QFrame#surfaceFooter {{
    background-color: {t.surface_alt};
    border: none;
    border-top: 1px solid {t.border};
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
}}
QFrame#dialogHeader {{
    background-color: {t.surface_alt};
    border: none;
    border-bottom: 1px solid {t.border};
}}
QFrame#sectionDivider {{
    background-color: {t.border};
    min-height: 1px;
    max-height: 1px;
    border: none;
}}
QFrame#statChip {{
    background-color: {t.surface};
    border: 1px solid {t.border};
    border-radius: 8px;
}}
QLabel#statChipLabel {{
    color: {t.text_dim};
}}
QLabel#statChipValue {{
    color: {t.text};
    font-weight: 600;
}}
QLabel#subtitleLabel {{
    color: {t.text_muted};
}}
QLabel#mutedLabel {{
    color: {t.text_dim};
}}
QLabel#sectionHeading {{
    color: {t.text_muted};
    font-weight: 600;
}}
QLabel#fileChip {{
    background-color: {t.surface};
    color: {t.text_muted};
    border: 1px solid {t.border};
    border-radius: 6px;
    padding: 2px 8px;
}}
QLabel#keycapBadge {{
    background-color: {t.surface};
    color: {t.text_dim};
    border: 1px solid {t.border};
    border-radius: 5px;
    padding: 1px 6px;
}}
QLabel#pillAccent {{
    background-color: {t.accent_soft};
    color: {t.winner_green};
    border: 1px solid {t.accent_border};
    border-radius: 10px;
    padding: 2px 10px;
    font-weight: 600;
}}
QLabel#pillHold {{
    background-color: {t.hold_soft};
    color: {t.hold_accent};
    border: 1px solid {t.hold_border};
    border-radius: 10px;
    padding: 2px 10px;
    font-weight: 600;
}}
QLabel#pillGold {{
    background-color: {t.gold_soft};
    color: {t.gold};
    border: 1px solid {t.gold_border};
    border-radius: 10px;
    padding: 2px 10px;
    font-weight: 600;
}}
QLabel#pillNeutral {{
    background-color: {t.button_bg};
    color: {t.text_muted};
    border: 1px solid {t.border};
    border-radius: 10px;
    padding: 2px 10px;
    font-weight: 600;
}}
QLabel#pillDanger {{
    background-color: {t.danger_soft};
    color: {t.forfeit_red};
    border: 1px solid {t.forfeit_red};
    border-radius: 10px;
    padding: 2px 10px;
    font-weight: 600;
}}
"""


def _input_and_view_rules(t: ThemePalette) -> str:
    return f"""
QLineEdit, QSpinBox, QComboBox {{
    background-color: {t.bg};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 8px;
    padding: 4px 12px;
    selection-background-color: {t.accent_strong};
    selection-color: #ffffff;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {t.text_muted};
}}
QFrame#stepperBox {{
    background-color: {t.bg};
    border: 1px solid {t.border_strong};
    border-radius: 8px;
}}
QSpinBox#stepperSpin, QSpinBox#stepperSpin:focus {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
    padding: 0px 4px;
    font-weight: 600;
}}
QToolButton#stepperBtn {{
    background-color: transparent;
    color: {t.text_muted};
    border: none;
    padding: 0px 12px;
    font-weight: 600;
}}
QToolButton#stepperBtn:hover {{
    background-color: {t.button_bg};
    color: {t.text};
}}
QToolButton#stepperBtn:pressed {{
    background-color: {t.button_pressed};
}}
QToolButton#stepperBtn:disabled {{
    color: {t.text_dim};
    background-color: transparent;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    width: 26px;
}}
QComboBox::down-arrow {{
    image: none;
    width: 0px;
    height: 0px;
}}
QComboBox QAbstractItemView {{
    background-color: {t.surface};
    color: {t.text};
    border: 1px solid {t.border_strong};
    selection-background-color: {t.accent_soft};
    selection-color: {t.text};
}}
QListWidget, QTreeWidget {{
    background-color: {t.surface};
    alternate-background-color: {t.surface_alt};
    color: {t.text};
    border: 1px solid {t.border};
    border-radius: 10px;
    outline: none;
}}
QListWidget#rosterList, QTreeWidget#surfaceTree {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
}}
QListWidget::item {{
    padding: 6px 10px;
    border-radius: 6px;
}}
QTreeWidget::item {{
    padding: 4px 4px;
}}
QListWidget::item:hover, QTreeWidget::item:hover {{
    background-color: {t.surface_alt};
}}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background-color: {t.accent_soft};
    color: {t.text};
}}
QHeaderView::section {{
    background-color: {t.surface_alt};
    color: {t.text_muted};
    border: none;
    border-bottom: 1px solid {t.border};
    padding: 7px 10px;
    font-weight: 600;
}}
QGraphicsView {{
    background-color: {t.bg};
    border: 1px solid {t.border};
    border-radius: 10px;
}}
QWidget#bracketHeadingBar {{
    background-color: {t.surface_alt};
    border-bottom: 1px solid {t.border};
}}
QWidget#bracketHeadingBar QLabel {{
    color: {t.text_muted};
    font-weight: 600;
    background: transparent;
}}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{
    background-color: {t.bg};
    border: none;
}}
QSplitter::handle {{
    background-color: {t.border};
    border-radius: 2px;
}}
QSplitter::handle:hover {{
    background-color: {t.accent};
}}
QScrollBar:vertical, QScrollBar:horizontal {{
    background: transparent;
    border: none;
    margin: 2px;
}}
QScrollBar:vertical {{
    width: 10px;
}}
QScrollBar:horizontal {{
    height: 10px;
}}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background-color: {t.border_strong};
    border-radius: 5px;
    min-height: 28px;
    min-width: 28px;
}}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{
    background-color: {t.text_dim};
}}
QScrollBar::add-line, QScrollBar::sub-line,
QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
    border: none;
}}
QMessageBox {{
    background-color: {t.surface};
    color: {t.text};
}}
"""


def build_stylesheet(theme: ThemePalette = THEME) -> str:
    """Assemble the complete QSS stylesheet for the Felt Emerald dark theme."""
    return (
        _base_and_button_rules(theme)
        + _surface_and_label_rules(theme)
        + _input_and_view_rules(theme)
    )


def apply_theme(target: QApplication | QWidget, theme: ThemePalette = THEME) -> None:
    """Apply the Felt Emerald palette and stylesheet to an application or top-level window."""
    palette = build_qpalette(theme)
    application = QApplication.instance()
    if isinstance(application, QApplication):
        application.setPalette(palette)
    target.setPalette(palette)
    target.setStyleSheet(build_stylesheet(theme))


def propagate_font(root: QWidget, font: QFont) -> None:
    """Apply a scaled point size to a widget and its QSS-styled child controls."""
    point_size = font.pointSizeF()
    root.setFont(font)
    widgets: list[QWidget] = [
        *root.findChildren(QLabel),
        *root.findChildren(QPushButton),
        *root.findChildren(QLineEdit),
        *root.findChildren(QSpinBox),
        *root.findChildren(QComboBox),
        *root.findChildren(QListWidget),
        *root.findChildren(QTreeWidget),
        *root.findChildren(QTextEdit),
    ]
    for child in widgets:
        child_font = QFont(child.font())
        child_font.setPointSizeF(point_size)
        child.setFont(child_font)
