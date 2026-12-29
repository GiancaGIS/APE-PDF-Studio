"""Translate validated PDF positions to native Qt UTF-16 cursor offsets."""
import unicodedata

from PySide6.QtCore import QPointF, QRectF, QTextBoundaryFinder
from PySide6.QtGui import QColor


class CaretMap:
    def __init__(self, raw, runs):
        self.rows = []
        # The worker composes accents in edited text and drops wrapping spaces.
        # Map grapheme boundaries back to the original, unmodified Qt document.
        finder = QTextBoundaryFinder(QTextBoundaryFinder.BoundaryType.Grapheme, raw)
        encoded = raw.encode('utf-16-le', errors='surrogatepass')
        offsets = [0]
        parts = []
        start = 0
        while (end := finder.toNextBoundary()) >= 0:
            part = encoded[2*start:2*end].decode('utf-16-le', errors='surrogatepass')
            part = unicodedata.normalize('NFC', part)
            parts.append(part)
            offsets.extend([end] * len(part))
            start = end
        text = ''.join(parts)
        pos = 0
        for word, box, points in runs:
            if not word:
                continue
            start = text.find(word, pos)
            if start < 0 or len(points) != len(word) + 1:
                self.rows.clear()
                return
            pos = start + len(word)
            vertical = points[0][0] == points[-1][0]
            stops = [(offsets[start+i], point[int(vertical)]) for i, point in enumerate(points)]
            self.rows.append((stops, box, vertical))
        if text[pos:].strip():
            self.rows.clear()

    def __bool__(self):
        return bool(self.rows)

    def nearest(self, point):
        def distance(row):
            _, (x0, y0, x1, y1), _ = row
            return max(x0 - point.x(), 0, point.x() - x1)**2 + max(y0 - point.y(), 0, point.y() - y1)**2
        stops, _, vertical = min(self.rows, key=distance)
        axis = point.y() if vertical else point.x()
        return min(stops, key=lambda stop: abs(stop[1] - axis))[0]

    def paint(self, painter, transform, selection, cursor, accent):
        tint = QColor(accent)
        tint.setAlpha(70)
        first, end = selection
        caret = None
        for stops, (x0, y0, x1, y1), vertical in self.rows:
            if stops[-1][0] < first:
                continue
            if stops[0][0] > end:
                break
            def region(a, b):
                rect = (QRectF(QPointF(x0, a), QPointF(x1, b)) if vertical else
                        QRectF(QPointF(a, y0), QPointF(b, y1)))
                return transform.mapRect(rect.normalized())
            if first != end:
                a = next((p for i, p in stops if i >= first), stops[-1][1])
                b = next((p for i, p in stops if i >= end), stops[-1][1])
                painter.fillRect(region(a, b), tint)
            elif cursor:
                pos = next((p for i, p in stops if i >= first), stops[-1][1])
                caret = region(pos, pos)
                if vertical:
                    caret.setHeight(2)
                else:
                    caret.setWidth(2)
        if caret is not None:
            painter.fillRect(caret, QColor(accent))
