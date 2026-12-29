"""Printable, passive measurement stamps. Only the worker creates PDF objects."""
from __future__ import annotations

import math
from uuid import uuid4

from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject,
                           NameObject, NumberObject, TextStringObject)

from ..documents.measurements import LIMITS, MAX_MEASURES, MAX_POINTS, UNITS, invalid, label, outline
from ..documents.page_coordinates import displayed_size, to_pdf


def _numbers(values):
    return ArrayObject(FloatObject(value) for value in values)


def _fmt(*numbers):
    return " ".join(f"{n:.8f}".rstrip("0").rstrip(".") for n in numbers)


def add_measurements(writer, records):
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_MEASURES:
        raise invalid()
    remaining = MAX_POINTS
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")
    }))
    for row in records:
        if not isinstance(row, dict) or set(row) != {"page", "kind", "points", "scale", "unit"}:
            raise invalid()
        number, kind, points, unit = row["page"], row["kind"], row["points"], row["unit"]
        if (type(number) is not int or not 0 <= number < len(writer.pages)
                or not isinstance(kind, str) or kind not in LIMITS
                or not isinstance(unit, str) or unit not in UNITS or not isinstance(points, list)):
            raise invalid()
        remaining -= len(points)
        if remaining < 0:
            raise invalid()
        page = writer.pages[number]
        width, height = displayed_size(page)
        if not all(math.isfinite(v) and 0 < v <= 14400 for v in (width, height)):
            raise invalid()
        for point in points:
            if (not isinstance(point, (list, tuple)) or len(point) != 2 or
                    any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= bound
                        for v, bound in zip(point, (width, height)))):
                raise invalid()
        text = label(kind, points, unit, row["scale"])
        path = outline(kind, points)
        xs, ys = zip(*points)
        # Keep the entire label on the page, including for edge-to-edge measurements.
        size = min(9, width / (len(text)*.62+1), height / 1.6)
        box_w, box_h = (len(text)*.62+1)*size, size*1.6
        left = max(0, min(width-box_w, (min(xs)+max(xs)-box_w)/2))
        top = min(ys)-box_h-3
        if top < 0:
            top = min(height-box_h, max(ys)+3)
        x0, y0 = max(0, min(min(xs)-3, left)), max(0, min(min(ys)-3, top))
        x1, y1 = min(width, max(max(xs)+3, left+box_w)), min(height, max(max(ys)+3, top+box_h))
        a, b = to_pdf(page, x0, y0)
        c, d = to_pdf(page, x1, y1)
        rect = min(a,c), min(b,d), max(a,c), max(b,d)

        # Map displayed points into local, unrotated PDF space. The second flip
        # below makes the caption upright in displayed coordinates.
        ox, oy = to_pdf(page, 0, 0)
        ux, uy = to_pdf(page, 1, 0)
        vx, vy = to_pdf(page, 0, 1)
        matrix = _fmt(ux-ox, uy-oy, vx-ox, vy-oy, ox-rect[0], oy-rect[1])
        commands = ["q", matrix+" cm", "0.02 0.38 0.75 RG 1.25 w 1 J 1 j", _fmt(*path[0])+" m"]
        commands.extend(_fmt(*point)+" l" for point in path[1:])
        commands.append("S 0.02 0.29 0.59 rg")
        commands.extend(_fmt(x-1.6, y-1.6, 3.2, 3.2)+" re f" for x, y in path)
        commands.extend([_fmt(left, top, box_w, box_h)+" re f", "1 g BT /F1 "+_fmt(size)+" Tf",
                         "1 0 0 -1 "+_fmt(left+size*.45, top+size*1.14)+" Tm",
                         "<"+text.encode("cp1252").hex()+"> Tj ET Q"])
        appearance = DecodedStreamObject()
        appearance.set_data("\n".join(commands).encode("ascii"))
        appearance.update({
            NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
            NameObject("/BBox"): _numbers([0, 0, rect[2]-rect[0], rect[3]-rect[1]]),
            NameObject("/Resources"): DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        })
        stamp = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Stamp"),
            NameObject("/Name"): NameObject("/APEMeasure"), NameObject("/Rect"): _numbers(rect),
            NameObject("/F"): NumberObject(4), NameObject("/NM"): TextStringObject(uuid4().hex),
            NameObject("/Contents"): TextStringObject(f"{text}  (1:{row['scale']:.10g})"),
            NameObject("/AP"): DictionaryObject({NameObject("/N"): writer._add_object(appearance)})
        })
        writer.add_annotation(page_number=number, annotation=stamp)
