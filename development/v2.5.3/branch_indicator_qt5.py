# coding: utf-8
"""Palette-aware expand/collapse glyphs for Qt5 item delegates.

This module is Xingli-owned and does not import or redistribute MO2 Improved.
"""
import math
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen, QPixmap


def _luminance(color):
    def linear(channel):
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
    return sum(weight * linear(value) for weight, value in
               zip((0.2126, 0.7152, 0.0722), (color.redF(), color.greenF(), color.blueF())))


def _contrast(a, b):
    x, y = sorted((_luminance(a), _luminance(b)))
    return (y + 0.05) / (x + 0.05)


def arrow_colors(palette, selected, background=None):
    fg = QColor(palette.color(QPalette.HighlightedText if selected else QPalette.Text))
    bg = QColor(background) if background is not None else QColor(
        palette.color(QPalette.Highlight if selected else QPalette.Base))
    fg.setAlpha(255)
    if not bg.isValid():
        bg = QColor(palette.color(QPalette.Base))
    bg.setAlpha(255)
    if _contrast(fg, bg) < 4.5:
        fg = max((QColor(Qt.black), QColor(Qt.white)), key=lambda c: _contrast(c, bg))
    return fg, bg


def branch_indicator(size, opened, selected, palette, dpr=1.0, background=None, cache=None):
    """Render a chevron using unambiguous Qt5 QPainterPath overloads.

    The branch stylesheet may intentionally hide native images. No themed
    primitive is used for this replacement; the palette remains theme-aware.
    """
    width, height = size.width(), size.height()
    if width <= 0 or height <= 0:
        return QPixmap()
    dpr = float(dpr)
    if not math.isfinite(dpr) or dpr <= 0:
        dpr = 1.0
    color, bg = arrow_colors(palette, selected, background)
    key = (width, height, bool(opened), bool(selected), dpr, color.rgba(), bg.rgba())
    if cache is not None and key in cache:
        return cache[key]
    pixmap = QPixmap(max(1, math.ceil(width * dpr)), max(1, math.ceil(height * dpr)))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.Antialiasing, True)
        extent = min(4.5, max(0.5, (min(width, height) - 2.0) / 2.0))
        pen = QPen(color)
        pen.setWidthF(min(1.8, max(0.65, extent * 0.45)))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        cx, cy = width / 2.0, height / 2.0
        path = QPainterPath()
        if opened:
            path.moveTo(cx - extent, cy - extent * 0.48)
            path.lineTo(cx, cy + extent * 0.52)
            path.lineTo(cx + extent, cy - extent * 0.48)
        else:
            path.moveTo(cx - extent * 0.48, cy - extent)
            path.lineTo(cx + extent * 0.52, cy)
            path.lineTo(cx - extent * 0.48, cy + extent)
        painter.drawPath(path)
    finally:
        painter.end()
    if cache is not None:
        if len(cache) >= 256:
            cache.clear()
        cache[key] = pixmap
    return pixmap
