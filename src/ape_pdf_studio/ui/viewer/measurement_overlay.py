"""Paint in viewport coordinates. The loupe reuses already available page content."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF

from ...core.documents.measurements import outline


def _caption(painter, text, anchor, viewport, color):
    font = QFont(painter.font())
    font.setBold(True)
    painter.setFont(font)
    metrics = QFontMetrics(font)
    text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(10, int(viewport.width()-24)))
    width, height = metrics.horizontalAdvance(text)+16, metrics.height()+9
    x = max(3, min(viewport.width()-width-3, anchor.x()-width/2))
    y = anchor.y()-height-10
    if y < 3:
        y = anchor.y()+14
    rect = QRectF(x, min(viewport.height()-height-3, y), width, height)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawRoundedRect(rect, 6, 6)
    painter.setPen(Qt.GlobalColor.white)
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


def draw_measurement(painter, transform, viewport, kind, points, caption, selected=False, live=False):
    if not points:
        return
    path = outline(kind, points) if len(points) > 1 else points
    vertices = QPolygonF([transform.map(QPointF(*p)) for p in path])
    bounds = vertices.boundingRect()
    if not bounds.adjusted(-150, -44, 150, 44).intersects(viewport):
        return
    color = QColor("#075eae" if selected or live else "#12645d")
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if kind in ("area", "rectangle") and len(path) >= 4:
        painter.setBrush(QColor(color.red(), color.green(), color.blue(), 26))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(vertices)
    if len(vertices) > 1:
        painter.setPen(QPen(QColor(255, 255, 255, 195), 4))
        painter.drawPolyline(vertices)
        pen = QPen(color, 2 if selected or live else 1.5)
        if live:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawPolyline(vertices)
    if kind == "angle" and len(vertices) == 3:
        a, b, c = vertices
        radius = min(32., (a-b).manhattanLength()*.3, (c-b).manhattanLength()*.3)
        start = math.degrees(math.atan2(b.y()-a.y(), a.x()-b.x()))
        end = math.degrees(math.atan2(b.y()-c.y(), c.x()-b.x()))
        span = (end-start+180) % 360 - 180
        painter.drawArc(QRectF(b.x()-radius, b.y()-radius, 2*radius, 2*radius),
                        round(start*16), round(span*16))
    painter.setPen(QPen(color, 1.6))
    painter.setBrush(Qt.GlobalColor.white)
    for vertex in vertices:
        painter.drawEllipse(vertex, 3.5, 3.5)
    if caption:
        anchor = vertices[-1] if live and kind not in ("area", "rectangle", "perimeter") else QPointF(
            bounds.center().x(), bounds.top())
        _caption(painter, caption, anchor, viewport, color)
    painter.restore()


def draw_loupe(painter, view, page, position, vectors):
    port = QRectF(view.viewport().rect())
    radius = 48
    if min(port.width(), port.height()) < 2*radius+12:
        return
    center = QPointF(position.x() + (74 if position.x()+130 < port.width() else -74),
                     position.y() + (-74 if position.y() > 130 else 74))
    center.setX(max(radius+4, min(port.width()-radius-4, center.x())))
    center.setY(max(radius+4, min(port.height()-radius-4, center.y())))
    clip = QPainterPath()
    clip.addEllipse(center, radius, radius)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.fillPath(clip, Qt.GlobalColor.white)
    painter.save()
    painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)
    painter.translate(center)
    painter.scale(3, 3)
    painter.translate(-position)
    rect = view.page_rects()[page].translated(-view.horizontalScrollBar().value(),
                                              -view.verticalScrollBar().value())
    view.paint_cached_page(painter, page, rect, port, vectors)
    painter.restore()
    for color, thickness in (("white", 4), ("#075eae", 1.5)):
        painter.setPen(QPen(QColor(color), thickness))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, radius, radius)
        for delta in (QPointF(1, 0), QPointF(0, 1)):
            for sign in (-1, 1):
                painter.drawLine(center+delta*(sign*3), center+delta*(sign*15))
    painter.restore()
