"""Consistent vector icons without external assets."""
from functools import lru_cache
from importlib.resources import files

from PySide6.QtCore import QByteArray, QPointF, Qt
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from .theme import dark_appearance, theme_color

@lru_cache(maxsize=1)
def application_icon():
    renderer = QSvgRenderer(QByteArray(files("ape_pdf_studio").joinpath("assets/app-icon.svg").read_bytes()))
    if not renderer.isValid():
        raise RuntimeError("Invalid application icon SVG")
    result = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256, 512):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter)
        painter.end()
        result.addPixmap(pixmap)
    return result


# Each glyph uses a 24-point canvas. Layers are a tinted silhouette, a
# saturated detail, an outline and an optional cutout on the solid area.
_GLYPHS = {
    "open": ("amber", "M2 19V5Q2 4 3 4H9L12 7H20V11H5Z",
             "M2 20L5 10H23L20 20Z", "M2 19V5Q2 4 3 4H9L12 7H19V9"),
    "save": ("accent", "", "M4 2H17L22 7V20Q22 22 20 22H4Q2 22 2 20V4Q2 2 4 2",
             "", "M7 3V9H16V3M7 21V14H17V21"),
    "print": ("violet", "M3 9H21V18H3Z", "M6 3H18V8H6Z",
              "M6 17H3V9H21V17H18M6 14H18V21H6ZM17 11.5H18"),
    "sidebar": ("accent", "M3 4H21V20H3Z", "M4 5H9V19H4Z", "M3 4H21V20H3ZM9 4V20"),
    "page": ("red", "M5 2H14L20 8V22H5Z", "M14 2V8H20Z",
             "M5 2H14L20 8V22H5ZM9 12H16M9 16H14"),
    "blank": ("accent", "M5 2H14L20 8V22H5Z", "M14 2V8H20Z", "M5 2H14L20 8V22H5Z"),
    "insert": ("teal", "M5 2H14L20 8V22H5Z", "M14 2V8H20Z",
               "M5 2H14L20 8V22H5ZM9 14H16M12.5 10.5V17.5"),
    "organize": ("accent", "M3 3H10V10H3ZM14 14H21V21H14Z",
                 "M14 3H21V10H14ZM3 14H10V21H3Z", "M3 3H10V10H3ZM14 14H21V21H14Z"),
    "edit_text": ("violet", "", "M3 4H19V7H12V17H15V20H6V17H9V7H3Z",
                  "M14 20L15 17L21 11L23 13L17 19Z"),
    "draw": ("teal", "M5 13L15 3L21 9L11 19Z", "M3 21L5 13L11 19ZM14 5L17 2L22 7L19 10Z",
             "M3 21L5 13L16 2L22 8L11 19ZM14 5L19 10M13 22Q16 20 21 21"),
    "pencil": ("amber", "M3 21L5 14L16 3L21 8L10 19Z", "M14 5L17 2L22 7L19 10Z",
               "M3 21L5 14L16 3L21 8L10 19ZM5 14L10 19"),
    "eraser": ("rose", "M2 14L14 2L22 10L11 21H9Z", "M9 7L14 2L22 10L17 15Z",
               "M2 14L14 2L22 10L11 21H9ZM9 7L17 15M9 21H22"),
    "select_ink": ("accent", "M4 3V20L9 16L13 22L17 20L13 14H21Z", "",
                   "M4 3V20L9 16L13 22L17 20L13 14H21Z"),
    "style": ("violet", "", "M3 19H21V22H3Z", "M3 15L7 10L11 15L17 6L21 10"),
    "highlight": ("amber", "M5 13L16 2L22 8L11 19Z", "M3 18L6 13L11 18ZM3 20H21V23H3Z",
                  "M5 13L16 2L22 8L11 19ZM9 9L15 15"),
    "underline": ("rose", "", "M3 19H21V22H3Z", "M6 3V10A6 6 0 0 0 18 10V3"),
    "note": ("amber", "M3 3H21V15L15 21H3Z", "M14 14H21L14 21Z",
             "M3 3H21V15L15 21H3ZM7 8H17M7 12H12"),
    "copy": ("accent", "M8 7H21V21H8Z", "", "M8 7H21V21H8ZM15 4V3H3V16H5"),
    "stamp": ("violet", "M4 17V14L10 12V10A4 4 0 1 1 14 10V12L20 14V17Z",
              "M3 19H21V22H3Z", "M4 17V14L10 12V10A4 4 0 1 1 14 10V12L20 14V17Z"),
    "image": ("teal", "M3 4H21V20H3Z", "M3 18L8 12L12 16L17 10L21 14V20H3ZM7 9A2 2 0 1 0 11 9A2 2 0 1 0 7 9",
              "M3 4H21V20H3Z"),
    "edit_image": ("teal", "M3 4H20V18H3Z", "M3 18L8 11L13 16L10 19H3Z",
                   "M10 19H3V4H20V8M13 21L14 17L20 11L23 14L17 20Z"),
    "bookmark": ("amber", "M6 3H18V21L12 16L6 21Z", "M6 3H18V8H6Z", "M6 3H18V21L12 16L6 21Z"),
    "number": ("violet", "", "", "M9 3L6 21M18 3L15 21M4 9H21M3 15H20"),
    "form": ("teal", "M4 3H20V21H4Z", "", "M4 3H20V21H4ZM8 8H16M8 14L11 17L16 12"),
    "prepare_form": ("accent", "M4 3H20V21H4Z", "M5 4H19V9H5Z", "M4 3H20V21H4ZM9 15H15M12 12V18"),
    "ocr": ("violet", "", "", "M3 8V3H8M16 3H21V8M3 16V21H8M16 21H21V16M8 17L12 7L16 17M10 14H14"),
    "tools": ("violet", "", "M5 2H11V8H5ZM13 9H19V15H13ZM5 16H11V22H5Z",
              "M2 5H21M3 12H21M3 19H21"),
    "compress": ("teal", "M3 3H21V21H3Z", "", "M4 10H10V4M10 10L3 3M14 20V14H20M14 14L21 21M4 15V20H9M15 4H20V9"),
    "split": ("violet", "", "", "M8 3H16M12 3V11L5 17V22M12 11L19 17V22M2 19L5 22L8 19M16 19L19 22L22 19"),
    "extract": ("teal", "M4 3H14V21H4Z", "", "M14 8V3H4V21H14V16M9 12H22M18 8L22 12L18 16"),
    "watermark": ("accent", "M12 2Q4 11 4 15A8 7 0 0 0 20 15Q20 11 12 2", "",
                  "M12 2Q4 11 4 15A8 7 0 0 0 20 15Q20 11 12 2M8 15Q8 18 11 18"),
    "signature": ("violet", "", "M3 20H21V22H3Z", "M3 17Q12 6 8 3Q4 2 6 11Q8 21 12 12Q12 20 16 14Q16 18 21 15"),
    "delete": ("red", "M6 7H18L17 21H7Z", "", "M6 7H18L17 21H7ZM4 6H20M9 3H15M10 10V17M14 10V17"),
    "measure_distance": ("teal", "M2 16L16 2L22 8L8 22Z", "", "M2 16L16 2L22 8L8 22ZM6 12L9 15M9 9L11 11M12 6L15 9M15 3L17 5"),
    "measure_rectangle": ("accent", "M3 5H21V19H3Z", "", "M3 5H21V19H3ZM7 5V8M11 5V7M15 5V8M3 10H6M3 14H5"),
    "measure_polyline": ("teal", "", "", "M3 18L9 6L15 16L21 5M2 17H4V19H2ZM8 5H10V7H8ZM14 15H16V17H14ZM20 4H22V6H20Z"),
    "measure_perimeter": ("accent", "", "", "M3 9L12 3L21 9L18 21H6ZM2 8H4V10H2ZM11 2H13V4H11ZM20 8H22V10H20ZM5 20H7V22H5ZM17 20H19V22H17Z"),
    "measure_area": ("teal", "M3 9L12 3L21 9L18 21H6Z", "", "M3 9L12 3L21 9L18 21H6ZM5 15L14 6M7 20L18 9M13 20L19 14"),
    "measure_angle": ("violet", "M4 19L13 10Q17 14 17 19Z", "", "M20 3L4 19H22M12 11Q16 14 16 19"),
    "measure_calibrate": ("amber", "M4 6H20V18H4Z", "", "M4 4V20M20 4V20M4 12H20M8 8L4 12L8 16M16 8L20 12L16 16"),
    "filters": ("accent", "", "", "M3 6H7M11 6H21M3 12H14M18 12H21M3 18H7M11 18H21M7 4H11V8H7ZM14 10H18V14H14ZM7 16H11V20H7Z"),
    "search": ("accent", "M3 10A7 7 0 1 0 17 10A7 7 0 1 0 3 10", "", "M3 10A7 7 0 1 0 17 10A7 7 0 1 0 3 10M15 15L21 21"),
    "info": ("accent", "", "M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12", "", "M12 11V17M12 7V7.4"),
    "attachment": ("violet", "", "", "M19 11L10 20A5 5 0 0 1 3 13L13 3A4 4 0 0 1 19 9L10 18A2 2 0 0 1 7 15L16 6"),
    "rotate": ("accent", "", "", "M3 10A9 9 0 1 1 6 19M3 4V10H9"),
    "rotate_right": ("accent", "", "", "M21 10A9 9 0 1 0 18 19M21 4V10H15"),
    "undo": ("accent", "", "", "M9 4L3 10L9 16M3 10H13Q21 10 21 19"),
    "redo": ("accent", "", "", "M15 4L21 10L15 16M21 10H11Q3 10 3 19"),
    "close": ("muted", "", "", "M6 6L18 18M6 18L18 6"),
    "confirm": ("teal", "", "", "M4 12L9 17L20 6"),
    "original": ("accent", "", "", "M2 12Q12 -2 22 12Q12 26 2 12ZM9 12A3 3 0 1 0 15 12A3 3 0 1 0 9 12"),
    "bold_text": ("accent", "", "", "M7 4H13Q21 4 16 11Q23 19 14 20H7ZM8 4V20M7 11H16"),
    "italic_text": ("accent", "", "", "M11 4H20M4 20H13M15 4L9 20"),
    "more": ("muted", "", "", "M5 12V12.5M12 12V12.5M19 12V12.5"),
    "paragraph": ("violet", "", "", "M4 5H20M4 10H20M4 15H20M4 20H13"),
    "new_text": ("accent", "", "", "M3 8V5H15V8M9 5V19M6 19H12M18 11V19M14 15H22"),
    "exit": ("muted", "M3 3H12V21H3Z", "", "M12 7V3H3V21H12V17M9 12H22M17 7L22 12L17 17"),
    "fit_page": ("accent", "M8 5H16V19H8Z", "", "M7 3H3V7M17 3H21V7M3 17V21H7M21 17V21H17M8 5H16V19H8Z"),
    "reunite": ("teal", "M3 3H21V21H3Z", "", "M3 3H21V21H3ZM3 8H21M6 14H11L8 11M11 14L8 17M18 14H13L16 11M13 14L16 17"),
    "updates": ("teal", "", "", "M3 9A9 9 0 0 1 19 6L21 9M21 4V9H16M21 15A9 9 0 0 1 5 18L3 15M3 20V15H8"),
    "prev": ("accent", "", "", "M15 5L8 12L15 19"),
    "next": ("accent", "", "", "M9 5L16 12L9 19"),
    "up": ("accent", "", "", "M5 15L12 8L19 15"),
    "down": ("accent", "", "", "M5 9L12 16L19 9"),
    "minus": ("accent", "", "", "M5 12H19"),
    "plus": ("accent", "", "", "M5 12H19M12 5V19"),
    "width": ("accent", "", "", "M3 7V17M21 7V17M4 12H20M7 8L3 12L7 16M17 8L21 12L17 16"),
}

def pen_cursor(color, device_pixel_ratio=1.0):
    """Draw at the screen's resolution; the nib is the actual drawing point."""
    pixmap = QPixmap(round(32 * device_pixel_ratio), round(32 * device_pixel_ratio))
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    outline = QPainterPath(QPointF(4, 28))
    for point in ((7, 19), (23, 3), (29, 9), (13, 25)):
        outline.lineTo(*point)
    outline.closeSubpath()
    # A light halo and dark edge keep the pen visible over any page content.
    painter.setPen(QPen(QColor('white'), 3.5, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(QColor(color))
    painter.drawPath(outline)
    edge = QPen(QColor('#182537'), 1.3, Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(edge)
    painter.drawPath(outline)
    nib = QPainterPath(QPointF(4, 28))
    nib.lineTo(7, 19)
    nib.lineTo(13, 25)
    nib.closeSubpath()
    painter.setBrush(QColor('white'))
    painter.drawPath(nib)
    painter.drawLine(QPointF(4, 28), QPointF(8, 24))
    painter.setPen(QPen(QColor('white'), 1.4))
    painter.drawLine(QPointF(20, 6), QPointF(26, 12))
    painter.end()
    return QCursor(pixmap, 4, 28)


def eraser_cursor(device_pixel_ratio=1.0):
    pixmap = QPixmap(round(32 * device_pixel_ratio), round(32 * device_pixel_ratio))
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath(QPointF(4, 22))
    for point in ((18, 7), (29, 17), (16, 29), (12, 29), (4, 22)):
        path.lineTo(*point)
    painter.setPen(QPen(QColor('white'), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(QColor('#f4b6c9'))
    painter.drawPath(path)
    painter.setPen(QPen(QColor('#283446'), 1.3))
    painter.drawPath(path)
    painter.drawLine(QPointF(11, 14), QPointF(23, 24))
    painter.end()
    return QCursor(pixmap, 4, 22)


_PALETTE = {
    # Outline, fill and dark-mode highlight.
    "amber": ("#b75a06", "#f5a00b", "#ffcb62"),
    "teal": ("#007e75", "#08ac93", "#4ce0c7"),
    "violet": ("#7039cf", "#8952df", "#c2a0ff"),
    "rose": ("#bf2172", "#ea438d", "#ff91c1"),
    "red": ("#c92940", "#ed4258", "#ff8695"),
}


@lru_cache(maxsize=384)
def _glyph_pixmap(name, outline, solid, detail, size):
    _, tint, fill, line, *cutout = _GLYPHS[name]
    paths = []
    if tint:
        paths.append(f'<path fill="{solid}" fill-opacity=".2" d="{tint}"/>')
    if fill:
        paths.append(f'<path fill="{solid}" d="{fill}"/>')
    if line:
        paths.append(f'<path stroke="{outline}" d="{line}"/>')
    if cutout:
        paths.append(f'<path stroke="{detail}" d="{cutout[0]}"/>')
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           'stroke-width="2" stroke-linejoin="round" stroke-linecap="round">'
           + "".join(paths) + "</svg>")
    renderer = QSvgRenderer(QByteArray(svg.encode("ascii")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    return pixmap


def icon(name, color=None):
    role = _GLYPHS[name][0]
    detail = theme_color("on_accent")
    if color is not None:
        outline = solid = QColor(color).name()
        detail = theme_color("accent")
    elif role in _PALETTE:
        outline, solid, highlight = _PALETTE[role]
        if dark_appearance():
            outline = solid = highlight
    else:
        outline = solid = theme_color(role)
    result = QIcon()
    for size in (20, 48, 80):
        result.addPixmap(_glyph_pixmap(name, outline, solid, detail, size))
    disabled = theme_color("disabled_text")
    result.addPixmap(_glyph_pixmap(name, disabled, disabled, theme_color("surface"), 48), QIcon.Mode.Disabled)
    return result
