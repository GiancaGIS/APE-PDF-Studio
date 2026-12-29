"""Exercise real Qt pointer input and the isolated annotation worker."""
import threading

from PySide6.QtCore import QEvent, QPointF, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtPdf import QPdfDocumentRenderOptions
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from pypdf import PdfReader, PdfWriter

from test_gui import app, text_pdf, window, wait_for


def start(window):
    QTest.keyClick(window, Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    tool = window.current.measurements
    wait_for(tool.bar.isVisible)
    QTest.qWait(60)
    assert window.a_measure.isChecked() and tool.active
    return tool


def pos(tool, x, y, page=0):
    return tool.view.page_transform(page).map(QPointF(x, y)).toPoint()


def segment(tool, a, b, modifiers=Qt.KeyboardModifier.NoModifier):
    port = tool.view.viewport()
    QTest.mousePress(port, Qt.MouseButton.LeftButton, modifiers, pos=a)
    QTest.mouseMove(port, b)
    port.grab()
    QTest.mouseRelease(port, Qt.MouseButton.LeftButton, modifiers, pos=b)


def test_drag_measure_at_zoom_and_copy_without_rpc(window, monkeypatch):
    tab = window.current
    tool = start(window)
    assert tool.unit == "cm"
    assert tool.scale.currentText() == "1:1"
    original = tab.editor.call
    ui_calls = []
    main = threading.get_ident()

    def monitored(method, *args):
        if main == threading.get_ident():
            ui_calls.append(method)
        return original(method, *args)

    monkeypatch.setattr(tab.editor, "call", monitored)
    for zoom in (100, 160):
        tab.set_zoom(zoom)
        tab.jump_to_page(0)
        QTest.qWait(30)
        segment(tool, pos(tool, 70, 90), pos(tool, 142, 100), Qt.KeyboardModifier.ShiftModifier)
        points = tool.records[-1]["points"]
        assert points[0][1] == points[1][1]
        assert abs(points[1][0]-points[0][0]-72) < 1
        QTest.keyClick(tab.viewer, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        assert QApplication.clipboard().text() == tool.summary.text()
        assert tool.summary.text().endswith(" cm")
    assert not ui_calls and not tab.dirty
    QTest.keyClick(tab.viewer, Qt.Key.Key_Delete)
    assert len(tool.records) == 1
    QTest.keyClick(tab.viewer, Qt.Key.Key_Escape)
    assert not tool.active and not tool.bar.isVisible()
    window.a_measure.trigger()
    assert tool.active and len(tool.records) == 1
    window.a_draw.trigger()
    assert not tool.active and tab.ink.active
    window.a_measure.trigger()
    assert not tab.ink.active and tool.active
    window.a_note.trigger()
    assert not tool.active


def test_calibration_angles_polygons_and_history(window, monkeypatch):
    tool = start(window)
    port = tool.view.viewport()
    tool.tool.setCurrentIndex(tool.tool.findData("calibrate"))
    monkeypatch.setattr(QInputDialog, "getDouble", lambda *args: (300., True))
    a, b, c = pos(tool, 55, 100), pos(tool, 180, 100), pos(tool, 180, 200)
    segment(tool, a, b)
    assert tool.kind == "distance" and tool.factor(0) > 1 and tool.factor(1) == 1
    assert not tool.records
    segment(tool, a, b)
    assert tool.summary.text() == "300.00 cm"
    tool.units.setCurrentText("m")
    assert tool.summary.text() == "3.00 m"
    for kind in ("angle", "area", "perimeter", "polyline"):
        tool.tool.setCurrentIndex(tool.tool.findData(kind))
        for point in (a, b, c):
            QTest.mouseClick(port, Qt.MouseButton.LeftButton, pos=point)
        if kind == "angle":
            assert tool.summary.text() == "90.00°"
        elif kind == "area":
            QTest.mouseDClick(port, Qt.MouseButton.LeftButton, pos=c)
            assert tool.summary.text().endswith("m²")
        else:
            QTest.keyClick(tool.view, Qt.Key.Key_Return)
        assert tool.records[-1]["kind"] == kind
    assert len(tool.records) == 5
    tool._show_history()
    tool.menu.close()
    tool.menu.actions()[0].trigger()
    assert tool.selected == 0
    tool.delete_selected()
    assert len(tool.records) == 4
    tool.clear()
    assert not tool.records and not tool.save.isEnabled()


def test_add_printable_quotes_revision_and_undo(window, tmp_path, text_pdf, monkeypatch):
    tab = window.current
    tool = start(window)
    original = text_pdf.read_bytes()
    tool.tool.setCurrentIndex(tool.tool.findData("rectangle"))
    segment(tool, pos(tool, 50, 180), pos(tool, 200, 300))
    assert "×" in tool.summary.text() and "cm²" in tool.summary.text()
    assert not tab.dirty and tool.save.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    tool.save.click()
    assert not tab.dirty and len(tool.records) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    tool.save.click()
    assert tab.dirty and not tool.records
    output = tmp_path / "measurements.pdf"
    tab.editor.save_as(output)
    with PdfReader(output) as reader:
        assert reader.pages[0]["/Annots"][0].get_object()["/Subtype"] == "/Stamp"
    options = QPdfDocumentRenderOptions()
    options.setRenderFlags(QPdfDocumentRenderOptions.RenderFlag.Annotations)
    image = tab.pdf.render(0, QSize(400, 600), options)
    assert any(image.pixelColor(x, 220).red() < 200 for x in range(47, 54))
    tab.undo()
    assert not tab.editor.can_undo
    tab.redo()
    assert tab.editor.can_undo
    assert text_pdf.read_bytes() == original


def test_read_only_measurement_and_page_scales(window, text_pdf, tmp_path):
    other = tmp_path / "restricted.pdf"
    with PdfReader(text_pdf) as reader:
        writer = PdfWriter(clone_from=reader)
        writer.encrypt(user_password="", owner_password="owner", algorithm="AES-256")
        writer.write(other)
    window.open_pdf(other)
    assert window.current.editor.encrypted
    tool = start(window)
    tool.scale.setCurrentIndex(tool.scale.findData(100))
    tool.scale.activated.emit(tool.scale.currentIndex())
    assert tool.factor(0) == 100
    segment(tool, pos(tool, 40, 85), pos(tool, 120, 85))
    assert tool.records and not tool.save.isEnabled()
    tool.tab.jump_to_page(1)
    assert tool.page == 1 and tool.scale.currentText() == "1:1"
    tool.tab.jump_to_page(0)
    assert tool.page == 0 and tool.scale.currentText() == "1:100"
    window.tabs.setCurrentIndex(0)
    assert not window.current.measurements.active
    assert window.current.measurements.factor(0) == 1
    window.tabs.setCurrentIndex(1)
    assert tool.active and len(tool.records) == 1 and not tool.tab.dirty


def test_true_a4_width_subpixel_and_mouse_resolution(window, tmp_path):
    writer = PdfWriter()
    width = 210 * 72 / 25.4
    writer.add_blank_page(width=width, height=297 * 72 / 25.4)
    output = tmp_path / "a4.pdf"
    writer.write(output)
    window.open_pdf(output)
    tool = start(window)
    port = tool.view.viewport()
    for zoom in (65, 105):
        tool.tab.set_zoom(zoom)
        tool.tab.jump_to_page(0)
        transform = tool.view.page_transform(0)
        a = transform.map(QPointF(95, 160))
        b = transform.map(QPointF(95 + width/2, 160))
        for kind, point in ((QEvent.Type.MouseButtonPress, a), (QEvent.Type.MouseButtonRelease, b)):
            buttons = Qt.MouseButton.LeftButton if kind == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton
            event = QMouseEvent(kind, point, port.mapToGlobal(point), Qt.MouseButton.LeftButton, buttons,
                                Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(port, event)
        assert tool.summary.text() == "10.50 cm"
        segment(tool, a.toPoint(), b.toPoint())
        one_pixel_cm = 2.54 / (72 * transform.m11())
        assert abs(float(tool.summary.text().split()[0])-10.5) <= one_pixel_cm + .005
    tool.tab.fit_page()
    segment(tool, pos(tool, 0, 180), pos(tool, width+6, 180))
    assert tool.summary.text() == "21.00 cm"
