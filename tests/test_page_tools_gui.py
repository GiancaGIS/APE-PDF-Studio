"""Real offscreen GUI and broker integration for multi-page and image edits."""
import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog, QListWidget, QMessageBox
from pypdf import PdfReader

from test_gui import app, text_pdf, window, wait_for
from test_image_signature import signature_image
from ape_pdf_studio.ui.dialogs.page_tools import Organizer, BookmarkDialog, NumberDialog
from ape_pdf_studio.ui.dialogs.picture_tools import PictureDialog, StampDialog
from ape_pdf_studio.core.broker_editor import BrokerEditor
from ape_pdf_studio.core.documents import recovery


def test_create_pdf_from_images_menu(window, tmp_path, signature_image, monkeypatch):
    source = signature_image()
    target = tmp_path / "created.pdf"
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a: ([str(source)], ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))
    original_exec = QDialog.exec
    def accept_order(dialog):
        order = dialog.findChild(QListWidget)
        if order:
            assert order.count() == 1
            return QDialog.DialogCode.Accepted
        return original_exec(dialog)
    monkeypatch.setattr(QDialog, "exec", accept_order)
    window.a_create_images.trigger()
    assert window.current.editor.source == target
    assert window.current.count == 1 and len(window.current.editor.pictures(0)) == 1


def test_grid_and_transfer(window, text_pdf, tmp_path):
    source = window.current
    path = tmp_path / "second.pdf"
    path.write_bytes(text_pdf.read_bytes())
    window.open_pdf(path)
    target = window.current
    window.tabs.setCurrentWidget(source)
    organizer = Organizer(source, window)
    organizer.show()
    try:
        grid = organizer.grid
        wait_for(lambda: len(grid.cache) == 3, 10000)
        assert grid.item(0).isSelected()
        grid.item(2).setSelected(True)
        assert organizer.selected() == [0, 2]
        drag_page(grid, 0, 2, after=True)
        assert organizer.selected() == [1, 2]
        with PdfReader(source.editor.path) as reader:
            assert "page 2" in reader.pages[0].extract_text()
        grid.item(2).setSelected(False)
        organizer.modify("duplicate")
        assert grid.count() == 4
        organizer.transfer(True)
        assert target.count == 4 and source.count == 3
        assert target.editor.dirty and source.editor.dirty
        organizer.jump(grid.item(2))
        assert source.page == 2
    finally:
        organizer.close()
        organizer.deleteLater()


def drag_page(grid, source, target, *, after):
    start = grid.visualItemRect(grid.item(source)).center()
    end = grid.visualItemRect(grid.item(target)).center() + QPoint(35 if after else -35, 0)
    QTest.mousePress(grid.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(grid.viewport(), end)
    assert grid.marker == (target, after)
    assert not grid.grab().isNull()
    QTest.mouseRelease(grid.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert grid.marker is None


def test_drag_before_after_and_cancel(window):
    tab = window.current
    dialog = Organizer(tab, window)
    dialog.show()
    grid = dialog.grid
    def order():
        with PdfReader(tab.editor.path) as reader:
            return [int(page.extract_text().split("page ")[1][0]) for page in reader.pages]
    try:
        wait_for(lambda: len(grid.cache) == 3, 10000)
        drag_page(grid, 2, 0, after=False)
        assert order() == [3, 1, 2] and dialog.selected() == [0]
        drag_page(grid, 0, 1, after=True)
        assert order() == [1, 3, 2] and dialog.selected() == [1]
        revision = tab.editor.path
        drag_page(grid, 1, 2, after=False)
        assert tab.editor.path == revision
        start = grid.visualItemRect(grid.item(0)).center()
        end = grid.visualItemRect(grid.item(2)).center()
        QTest.mousePress(grid.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(grid.viewport(), end)
        QTest.keyClick(grid, Qt.Key.Key_Escape)
        QTest.mouseRelease(grid.viewport(), Qt.MouseButton.LeftButton, pos=end)
        assert grid.marker is None and dialog.isVisible() and tab.editor.path == revision
    finally:
        dialog.close()
        dialog.deleteLater()
    tab.undo()
    assert order() == [3, 1, 2]
    tab.redo()
    assert order() == [1, 3, 2]


def test_grid_wrap_scroll_and_external_pdf(window, text_pdf):
    tab = window.current
    dialog = Organizer(tab, window)
    grid = dialog.grid
    grid.setFixedSize(380, 240)
    dialog.show()
    try:
        wait_for(lambda: grid.verticalScrollBar().maximum() > 0)
        first = grid.visualItemRect(grid.item(0))
        second = grid.visualItemRect(grid.item(1))
        third = grid.visualItemRect(grid.item(2))
        assert second.top() == first.top() < third.top()
        assert grid._target(second.center() + QPoint(40, 0)) == (1, True)
        assert grid._target(QPoint(first.center().x(), third.top()+10)) == (2, False)
        assert grid._target(QPoint(-1, 50)) is None
        edge = QPoint(first.center().x(), grid.viewport().height()-4)
        QTest.mousePress(grid.viewport(), Qt.MouseButton.LeftButton, pos=first.center())
        QTest.mouseMove(grid.viewport(), edge)
        wait_for(lambda: grid.verticalScrollBar().value() > 0)
        QTest.mouseRelease(grid.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(-1, 25))
        assert not grid._scroll.isActive() and not tab.editor.dirty
        grid.verticalScrollBar().setValue(0)
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(text_pdf))])
        args = Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        point = second.center() + QPoint(-30, 0)
        event = QDragEnterEvent(point, *args)
        grid.dragEnterEvent(event)
        assert event.isAccepted()
        grid.dropEvent(QDropEvent(point, *args))
        assert tab.count == 6 and dialog.selected() == [1, 2, 3]
    finally:
        dialog.close()
        dialog.deleteLater()


def test_bookmark_and_number_controls(window):
    tab = window.current
    dialog = BookmarkDialog(tab, window)
    assert dialog.arguments() == ([(0, "First page", 0)],)
    dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0))
    dialog.add(True)
    dialog.page.setValue(2)
    assert dialog.arguments()[0][1][::2] == (1, 1)
    window._document_tool("update_bookmarks", (*dialog.arguments(), tab.editor.path))
    dialog.deleteLater()
    numbering = NumberDialog(window)
    window._document_tool("number_pages", (*numbering.arguments(), tab.editor.path))
    numbering.deleteLater()
    with PdfReader(tab.editor.path) as reader:
        assert reader.get_destination_page_number(reader.outline[1][0]) == 1
        assert "3" in reader.pages[2].extract_text()


def test_picture_placement_and_rotation(window, signature_image, monkeypatch):
    tab = window.current
    path = signature_image()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    window.a_image.trigger()
    assert tab.signature.active
    assert tab.signature.finish()
    dialog = PictureDialog(tab, tab.editor.pictures(0), window)
    dialog.show()
    assert not dialog.canvas.grab().isNull()
    dialog.angle.setCurrentIndex(1)
    dialog.xpos.setValue(10)
    dialog.ypos.setValue(12)
    assert not dialog.canvas.grab().isNull()
    window._document_tool("edit_picture", (*dialog.arguments(), tab.editor.path))
    dialog.close()
    dialog.deleteLater()
    assert tab.editor.pictures(0)[0][:2] == pytest.approx((10, 12), abs=.001)
    image = tab.pdf.render(0, tab.pdf.pagePointSize(0).toSize())
    assert image.pixelColor(55, 102).blue() > image.pixelColor(55, 102).red()
    stamp = StampDialog(window)
    stamp.text.setEditText("Studio")
    stamp.date.setChecked(True)
    method, text, color = stamp.arguments()
    assert text.startswith("Studio  ") and len(color) == 3
    tab.signature.place(tab.editor.prepare_stamp(text, color), "stamp")
    assert tab.signature.finish()
    stamp.deleteLater()


def test_recovery_after_interruption(window, tmp_path, monkeypatch):
    monkeypatch.setattr(recovery, "work_root", lambda: tmp_path)
    editor = window.current.editor
    editor.rotate(0, 90)
    checkpoint = editor._recovery
    assert checkpoint.path.exists() and not list(recovery.pending())
    editor.undo()
    assert not checkpoint.path.exists()
    editor.redo()
    editor.save_as(tmp_path / "saved.pdf")
    assert editor._recovery is None
    editor.rotate(1, 90)
    editor._recovery.close()
    editor._recovery = None
    recovered = tmp_path.parent / (tmp_path.name + "-restored.pdf")
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(recovered), ""))
    window.recover_documents()
    assert not list(recovery.pending())
    with PdfReader(recovered) as reader:
        assert reader.pages[0].rotation == reader.pages[1].rotation == 90
    assert window.current.editor.source == recovered


def test_discard_and_expiry(text_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(recovery, "work_root", lambda: tmp_path)
    editor = BrokerEditor(text_pdf)
    try:
        editor.recovery_enabled = True
        editor.rotate(1, 90)
        copy = editor._recovery
        assert copy.path.exists()
    finally:
        editor.close()
    assert not copy.path.exists()
    item = recovery.RecoveryCopy()
    item.path.write_bytes(text_pdf.read_bytes())
    item.close()
    assert not list(recovery.pending(max_age=-1))
    assert not item.path.exists()


def test_recovery_cancel_and_explicit_discard(window, text_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(recovery, "work_root", lambda: tmp_path)
    item = recovery.RecoveryCopy()
    item.path.write_bytes(text_pdf.read_bytes())
    item.close()
    answers = iter([QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.No])
    monkeypatch.setattr(QMessageBox, "question", lambda *a: next(answers))
    window.recover_documents()
    assert item.path.exists()
    window.recover_documents()
    assert not item.path.exists() and text_pdf.exists()
