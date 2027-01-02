"""Vector QPainter brand emblem and tournament format icons."""

from typing import Literal

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from theme import THEME

FormatIconKind = Literal["single", "double", "chip"]


def _canvas(size: int, dpr: float = 2.0) -> tuple[QPixmap, QPainter]:
    pixels = max(1, round(size * dpr))
    pixmap = QPixmap(pixels, pixels)
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pixmap, painter


def _stroke_pen(color: str, width: float) -> QPen:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _draw_trophy(painter: QPainter, box: QRectF, color: str) -> None:
    unit = box.width() / 24.0
    painter.save()
    painter.translate(box.topLeft())
    painter.scale(unit, unit)
    painter.setPen(_stroke_pen(color, 2.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)

    cup = QPainterPath(QPointF(6.0, 4.0))
    cup.lineTo(18.0, 4.0)
    cup.lineTo(18.0, 10.0)
    cup.arcTo(QRectF(6.0, 4.0, 12.0, 12.0), 0.0, -180.0)
    cup.closeSubpath()
    painter.drawPath(cup)

    left_handle = QPainterPath(QPointF(6.0, 5.0))
    left_handle.lineTo(2.0, 5.0)
    left_handle.lineTo(2.0, 7.0)
    left_handle.arcTo(QRectF(2.0, 5.0, 4.0, 4.0), 180.0, 90.0)
    left_handle.lineTo(6.0, 9.0)
    painter.drawPath(left_handle)

    right_handle = QPainterPath(QPointF(18.0, 5.0))
    right_handle.lineTo(22.0, 5.0)
    right_handle.lineTo(22.0, 7.0)
    right_handle.arcTo(QRectF(18.0, 5.0, 4.0, 4.0), 0.0, -90.0)
    right_handle.lineTo(18.0, 9.0)
    painter.drawPath(right_handle)

    painter.drawLine(QPointF(12.0, 16.0), QPointF(12.0, 20.0))
    painter.drawLine(QPointF(8.0, 20.0), QPointF(16.0, 20.0))
    painter.restore()


def _draw_single_bracket(painter: QPainter, box: QRectF, color: str) -> None:
    unit = box.width() / 24.0
    painter.save()
    painter.translate(box.topLeft())
    painter.scale(unit, unit)
    painter.setPen(_stroke_pen(color, 2.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)

    left = QPainterPath(QPointF(4.0, 6.0))
    left.lineTo(9.0, 6.0)
    left.lineTo(9.0, 18.0)
    left.lineTo(4.0, 18.0)
    painter.drawPath(left)
    painter.drawLine(QPointF(9.0, 12.0), QPointF(15.0, 12.0))

    right = QPainterPath(QPointF(15.0, 8.0))
    right.lineTo(20.0, 8.0)
    right.lineTo(20.0, 16.0)
    right.lineTo(15.0, 16.0)
    painter.drawPath(right)
    painter.restore()


def _draw_double_bracket(painter: QPainter, box: QRectF, color: str) -> None:
    unit = box.width() / 24.0
    painter.save()
    painter.translate(box.topLeft())
    painter.scale(unit, unit)
    painter.setPen(_stroke_pen(color, 2.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)

    for top, bottom in ((5.0, 11.0), (13.0, 19.0)):
        branch = QPainterPath(QPointF(3.0, top))
        branch.lineTo(8.0, top)
        branch.lineTo(8.0, bottom)
        branch.lineTo(3.0, bottom)
        painter.drawPath(branch)

    mid = QPainterPath(QPointF(8.0, 8.0))
    mid.lineTo(13.0, 8.0)
    mid.lineTo(13.0, 16.0)
    mid.lineTo(8.0, 16.0)
    painter.drawPath(mid)
    painter.drawLine(QPointF(13.0, 12.0), QPointF(21.0, 12.0))
    painter.restore()


def _draw_chip(painter: QPainter, box: QRectF, color: str) -> None:
    unit = box.width() / 24.0
    painter.save()
    painter.translate(box.topLeft())
    painter.scale(unit, unit)
    painter.setPen(_stroke_pen(color, 2.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)

    painter.drawEllipse(QPointF(12.0, 12.0), 8.0, 8.0)
    painter.drawEllipse(QPointF(12.0, 12.0), 4.0, 4.0)
    for start, end in (
        (QPointF(12.0, 4.0), QPointF(12.0, 8.0)),
        (QPointF(12.0, 16.0), QPointF(12.0, 20.0)),
        (QPointF(4.0, 12.0), QPointF(8.0, 12.0)),
        (QPointF(16.0, 12.0), QPointF(20.0, 12.0)),
    ):
        painter.drawLine(start, end)
    painter.restore()


_ACCENT_SOFT_COLOR = QColor(34, 197, 94, 31)
_ACCENT_BORDER_COLOR = QColor(34, 197, 94, 140)


def trophy_pixmap(size: int = 56, *, framed: bool = True) -> QPixmap:
    """Render the Felt Emerald trophy logo at the requested logical pixel size."""
    pixmap, painter = _canvas(size)
    if framed:
        radius = size * 0.28
        rect = QRectF(1.0, 1.0, size - 2.0, size - 2.0)
        painter.setPen(QPen(_ACCENT_BORDER_COLOR, 1.25))
        painter.setBrush(_ACCENT_SOFT_COLOR)
        painter.drawRoundedRect(rect, radius, radius)
        inset = size * 0.22
        box = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
        _draw_trophy(painter, box, THEME.accent)
    else:
        _draw_trophy(painter, QRectF(0.0, 0.0, float(size), float(size)), THEME.accent)
    painter.end()
    return pixmap


def format_icon_pixmap(kind: FormatIconKind, size: int = 40, *, framed: bool = True) -> QPixmap:
    """Render a vector icon for Single Elimination, Double Elimination, or Chip Tournament."""
    pixmap, painter = _canvas(size)
    if framed:
        radius = size * 0.22
        rect = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_ACCENT_SOFT_COLOR)
        painter.drawRoundedRect(rect, radius, radius)
        inset = size * 0.22
        box = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
    else:
        box = QRectF(0.0, 0.0, float(size), float(size))
    drawers = {
        "single": _draw_single_bracket,
        "double": _draw_double_bracket,
        "chip": _draw_chip,
    }
    drawers[kind](painter, box, THEME.accent)
    painter.end()
    return pixmap


def app_window_icon() -> QIcon:
    """Build a multi-resolution QIcon for the application window and taskbar."""
    icon = QIcon()
    for size in (24, 32, 48, 64, 128):
        icon.addPixmap(trophy_pixmap(size, framed=True))
    return icon
