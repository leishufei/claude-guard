"""Sky scene for the region cards: colours, sun, moon and stars by local hour."""

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainterPath

# Colours are (top, middle, horizon, hills) plus how visible the stars are.
_NIGHT = ("#0c1533", "#1d2f5e", "#2f4678", "#0b1430", 1.0)
_DAWN = ("#34508f", "#a06f92", "#d98a72", "#4a3a5f", 0.0)
_DAY = ("#1a5fb2", "#3b80c4", "#6cacdf", "#1c5885", 0.0)
_DUSK = ("#262a61", "#6f3f78", "#c8674d", "#2b1f49", 0.0)
_KEYFRAMES = (
    (0.0, _NIGHT), (4.8, _NIGHT), (6.2, _DAWN), (8.0, _DAY), (16.5, _DAY),
    (18.3, _DUSK), (19.2, _DUSK), (20.6, _NIGHT), (24.0, _NIGHT),
)
SUNRISE, SUNSET = 5.5, 19.5

HILL_HEIGHT = 58
_random = random.Random(8)
_STARS = tuple(
    (_random.uniform(0.02, 0.98), _random.uniform(0.04, 0.62),
     _random.choice((0.7, 0.8, 1.1)), _random.uniform(0.35, 0.95))
    for _ in range(34))


def _mix(first, second, amount):
    a, b = QColor(first), QColor(second)
    return QColor(*(round(x + (y - x) * amount) for x, y in (
        (a.red(), b.red()), (a.green(), b.green()), (a.blue(), b.blue()))))


def colors_at(hour):
    """Return (top, middle, horizon, hills, star visibility) for a local hour."""
    hour %= 24
    for (start, before), (end, after) in zip(_KEYFRAMES, _KEYFRAMES[1:]):
        if hour <= end:
            amount = (hour - start) / (end - start)
            return tuple(_mix(x, y, amount) for x, y in zip(
                before[:4], after[:4])) + (
                    before[4] + (after[4] - before[4]) * amount,)
    raise ValueError(hour)


def body_at(hour):
    """Return ("sun" or "moon", x, y) with x and y as fractions of the card."""
    hour %= 24
    if SUNRISE <= hour < SUNSET:
        kind, progress = "sun", (hour - SUNRISE) / (SUNSET - SUNRISE)
    else:
        kind = "moon"
        progress = ((hour - SUNSET) % 24) / (24 - SUNSET + SUNRISE)
    height = math.sin(math.pi * progress)
    return kind, 0.70 + 0.20 * progress, 0.82 - 0.44 * height


def _hills(rect, rounded):
    def at(x, y):
        return QPointF(rect.left() + rect.width() * x / 320,
                       rect.bottom() - HILL_HEIGHT + y)

    path = QPainterPath(at(0, HILL_HEIGHT))
    if rounded:
        path.lineTo(at(0, 40))
        path.cubicTo(at(50, 26), at(92, 24), at(140, 34))
        path.cubicTo(at(188, 44), at(240, 44), at(320, 24))
    else:
        for x, y in ((0, 34), (38, 18), (74, 33), (118, 17), (160, 30),
                     (206, 16), (252, 36), (320, 20)):
            path.lineTo(at(x, y))
    path.lineTo(at(320, HILL_HEIGHT))
    path.closeSubpath()
    return path


def paint_sky(painter, rect, hour, rounded_hills=False):
    """Fill ``rect`` with the sky at ``hour``; the caller sets any clipping."""
    top, middle, horizon, hills, stars = colors_at(hour)
    gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    gradient.setColorAt(0.0, top)
    gradient.setColorAt(0.65, middle)
    gradient.setColorAt(1.0, horizon)
    painter.fillRect(rect, gradient)
    painter.setPen(Qt.NoPen)

    if stars > 0:
        for x, y, radius, alpha in _STARS:
            painter.setBrush(QColor(255, 255, 255, round(
                255 * alpha * stars * (1 - y / 0.75))))
            painter.drawEllipse(
                QPointF(rect.left() + rect.width() * x,
                        rect.top() + rect.height() * y), radius, radius)

    kind, x, y = body_at(hour)
    center = QPointF(rect.left() + rect.width() * x,
                     rect.top() + rect.height() * y)
    disc = QPainterPath()
    disc.addEllipse(center, 17, 17)
    if kind == "moon":
        shade = QPainterPath()
        shade.addEllipse(QRectF(center.x() - 26, center.y() - 13, 34, 34))
        disc = disc.subtracted(shade)
    painter.setBrush(QColor("#f4f1e2" if kind == "moon" else "#fff1c9"))
    painter.drawPath(disc)

    painter.setBrush(hills)
    painter.drawPath(_hills(rect, rounded_hills))
