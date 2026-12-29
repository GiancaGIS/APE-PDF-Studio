"""Physical units, page coordinate transforms and transactional PDF stamps."""
import math

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NumberObject, NameObject, RectangleObject

from ape_pdf_studio.core.documents.measurements import calibration, label, measure
from ape_pdf_studio.core.editor import PDFEditor, PDFOperationError
from ape_pdf_studio.core.security.pdf_runtime import open_static_pdf
from ape_pdf_studio.core.workers.rpc_validation import result
from test_editor import pdf


def test_a4_and_scaled_physical_units():
    mm = 72 / 25.4
    a4 = [(0, 0), (210*mm, 297*mm)]
    assert measure("rectangle", a4, "cm", 1) == pytest.approx((21, 29.7, 623.7))
    segment = [(0, 0), (50*mm, 0)]
    assert label("distance", segment, "mm", 1) == "50.00 mm"
    assert label("distance", segment, "m", 100) == "5.00 m"
    assert label("distance", [(0, 0), (72, 0)], "in", 1) == "1.00 in"
    assert calibration(segment, 5, "m") == pytest.approx(100)
    assert calibration(segment, 25, "mm") == pytest.approx(.5)
    assert measure("rectangle", a4, "m", 100) == pytest.approx((21, 29.7, 623.7))


def test_open_and_closed_paths_angle_and_area():
    pts = [(0, 0), (72*3, 0), (72*3, 72*4)]
    assert measure("angle", pts, "mm", 100) == (90.,)
    assert measure("perimeter", pts, "in", 1) == (12.,)
    assert measure("polyline", pts, "in", 1) == (7.,)
    assert measure("area", pts, "in", 2) == (24.,)
    assert measure("area", pts[::-1], "in", 2) == (24.,)
    with pytest.raises(PDFOperationError):
        measure("area", [(0,0), (6,7), (0,6), (7,0)], "cm", 1)
    with pytest.raises(PDFOperationError):
        calibration([(1, 1)]*2, 1, "m")


def sample(**changes):
    return {**dict(kind="distance", page=0, unit="cm", scale=1, points=[(80, 150), (224, 150)]), **changes}


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_stamp_geometry_crop_rotation_userunit(tmp_path, rotation):
    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=600)
    page.cropbox = RectangleObject((20, 30, 380, 550))
    page.rotate(rotation)
    page[NameObject("/UserUnit")] = NumberObject(2)
    src = tmp_path / "geometry.pdf"
    writer.write(src)
    original = src.read_bytes()
    editor = PDFEditor(src)
    try:
        rev = editor.path
        editor.add_measurements([sample(), sample(kind="rectangle", points=[(30, 200), (190, 310)])], rev)
        saved = tmp_path / "marked.pdf"
        editor.save_as(saved)
        with PdfReader(saved) as reader:
            annotations = [item.get_object() for item in reader.pages[0]["/Annots"]]
            assert len(annotations) == 2
            assert annotations[0]["/Contents"] == "5.08 cm  (1:1)"
            assert all(a["/Subtype"] == "/Stamp" and a["/F"] & 4 and a["/AP"]["/N"] for a in annotations)
        with open_static_pdf(saved) as doc:
            pix = doc[0].get_pixmap(alpha=False)
            for x, y in ((81, 150), (222, 150), (30, 270), (190, 302)):
                assert any(pix.pixel(x+i, y+j)[2]-pix.pixel(x+i, y+j)[0] > 45
                           for i in range(-2, 3) for j in range(-2, 3))
        with pytest.raises(PDFOperationError):
            editor.add_measurements([sample()], rev)
        assert editor.undo() and editor.path == rev
        assert editor.redo()
        assert src.read_bytes() == original
    finally:
        editor.close()


def test_reject_invalid_geometry_or_packets_atomically(pdf):
    editor = PDFEditor(pdf)
    try:
        revision = editor.path
        for changes in ({"points": [(1, 2), (math.nan, 3)]}, {"points": [(1, 2), (1, 2)]},
                        {"points": [(0, 30), (500, 60)]}, {"points": [(2, 4)]*257},
                        {"scale": -1}, {"scale": math.inf}, {"unit": "pdf"},
                        {"kind": "injected"}, {"page": False}, {"extra": 0}):
            with pytest.raises(PDFOperationError):
                editor.add_measurements([sample(), sample(**changes)], revision)
            assert editor.path == revision and not editor.can_undo
        with pytest.raises(ValueError):
            result("add_measurements", {"ok": True})
    finally:
        editor.close()
