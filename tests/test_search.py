"""Literal matching, bounded IPC and integration with the protected viewer."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QInputDialog
from pypdf import PdfReader, PdfWriter

from ape_pdf_studio.core.documents.search import DEFAULTS, matches, terms
from ape_pdf_studio.core.errors import PDFOperationError
from test_gui import app, text_pdf, window, wait_for
from test_pdf_forms import form_pdf


@pytest.mark.parametrize("text,query,flags,expected", [
    ("😀 straße STRASSE", "strasse", {}, ["straße", "STRASSE"]),
    ("caffè cafe\u0301", "caffe", {}, []),
    ("caffè Caffe\u0301", "caffe", {"accents": True}, ["caffè", "Caffe\u0301"]),
    ("Caffe\u0300", "Caffè", {}, ["Caffe\u0300"]),
    ("par-\r\n ola", "parola", {}, ["par-\r\n ola"]),
    ("par-\nola", "parola", {"hyphens": False}, []),
    ("oﬃce\t\r\nfile", "office file", {"case": True}, ["oﬃce\t\r\nfile"]),
    ("test TEST tester pretest _test", "test", {"case": True, "whole": True}, ["test"]),
    ("casa case CASE", "ca;casa;case", {"multiple": True}, ["casa", "case", "CASE"]),
    ("A;B", "A;B", {}, ["A;B"]),
])
def test_original_offsets(text, query, flags, expected):
    options = {**DEFAULTS, **flags}
    assert [text[i:j] for i, j in matches(text, terms(query, options), options)] == expected


def test_search_bounds():
    for query, options in [("X"*4097, {}), ("a;"*12+"b", {"multiple": True}),
                           ("a", {"whole": 1}), ("b", {"unknown": False})]:
        with pytest.raises(ValueError):
            terms(query, options)


def test_floating_bar_scope_and_shortcuts(window):
    tab = window.current
    view = tab.viewer
    tab.jump_to_page(1)
    window.focus_search()
    panel = window.search_toolbar
    port = view.viewport()
    initial = port.size()
    window.search.setText("Alpha")
    wait_for(lambda: tab.search_model.count() == 3)
    assert tab.page == 1 and not tab.results.isVisible() and port.size() == initial
    assert panel.geometry().contains(port.mapTo(window, QPoint(port.width()-28, 28)))
    origin = panel.pos()
    QTest.mousePress(panel.grip, Qt.MouseButton.LeftButton, pos=QPoint(9, 9))
    QTest.mouseMove(panel.grip, QPoint(-35, 40))
    QTest.mouseRelease(panel.grip, Qt.MouseButton.LeftButton)
    assert panel.x() < origin.x() and panel.y() > origin.y()
    QTest.keyClick(window.search, Qt.Key.Key_Return)
    assert tab.page == 2
    QTest.keyClick(window.search, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert tab.page == 1
    panel.toggle_results()
    QTest.qWait(50)
    assert tab.results.isVisible()
    QTest.keyClick(window.search, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
    wait_for(panel.menu.isVisible)
    scopes = panel.menu.actions()[0].menu()
    panel.menu.close()
    scopes.actions()[1].trigger()
    wait_for(lambda: tab.search_model.state == "done")
    assert list(tab.search_model.by_page) == [1]
    panel.options_menu()
    case = next(action for action in panel.menu.actions() if action.isCheckable())
    panel.menu.close()
    case.trigger()
    assert tab.search_model.options["case"]
    tab.search_model.scope = "range"
    tab.search_model.range_pages = [0, 2]
    window._apply_search()
    wait_for(lambda: tab.search_model.state == "done")
    assert list(tab.search_model.by_page) == [0, 2]
    window.close_search()
    view.select_page_text(0)
    window.focus_search()
    assert window.search.text().startswith("Alpha beta PDF")


def test_search_across_tabs(window, text_pdf, tmp_path):
    first = window.current
    other = tmp_path / "second.pdf"
    other.write_bytes(text_pdf.read_bytes())
    window.open_pdf(other)
    second = window.current
    second.search_model.scope = "all"
    window.search.setText("PDF")
    window._apply_search()
    wait_for(lambda: first.search_model.count() == second.search_model.count() == 3)
    assert window.current is second and first._selected_search == -1
    window._search_step(-1)
    assert window.current is first and first.page == 2
    window._search_step(1)
    assert window.current is second and second.page == 0
    window.close_search()
    assert not first._query and not second._query


def test_notes_bookmarks_and_single_undo(window, text_pdf, monkeypatch):
    tab = window.current
    original = text_pdf.read_bytes()
    tab.apply_edit("add_note", 1, "Memo sicurezza")
    revision = tab.editor.path
    model = tab.search_model
    model.options.update(notes=True, fields=True, bookmarks=True, multiple=True)
    window.search.setText("Alpha;Memo;First")
    wait_for(lambda: model.state == "done")
    assert sorted(link.kind for link in model.results) == ["bookmarks", "notes", "text", "text", "text"]
    selected = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (selected.append(k["text"]), False))
    window._extract_search()
    assert selected == ["1,2,3"]
    monkeypatch.setattr(window, "_confirm_pdf_content", lambda *a: False)
    window._highlight_search()
    assert tab.editor.path == revision
    monkeypatch.setattr(window, "_confirm_pdf_content", lambda *a: True)
    window._highlight_search()
    assert tab.editor.path != revision
    with PdfReader(tab.editor.path) as reader:
        assert all(sum(a.get_object()["/Subtype"] == "/Highlight" for a in page["/Annots"]) == 1
                   for page in reader.pages)
    with pytest.raises(PDFOperationError):
        tab.editor.highlight_search([(0, [(1, 2, 3, 4)])], revision)
    window.undo()
    assert tab.editor.path == revision and text_pdf.read_bytes() == original


def test_cancel_invalid_response_and_stale_results(window):
    tab = window.current
    model = tab.search_model
    tab.set_search("Alpha")
    epoch = model.epoch
    model.cancel()
    model._complete(epoch, {"results": [], "empty": [], "truncated": False})
    assert model.state == "cancelled" and not model.count()
    tab.set_search("Other")
    model._complete(model.epoch, {"results": [{"page": 2, "kind": "text", "match": "Other",
        "rectangles": [(0, 0, float("inf"), 1)], "before": "", "after": ""}], "empty": [], "truncated": False})
    assert model.state == "error" and not model.count()
    with pytest.raises(PDFOperationError):
        tab.editor.call("qt_search", tab.editor.path, "A", [0]*9, {}, 2)


def test_form_search_tracks_revisions(window, form_pdf):
    window.open_pdf(form_pdf)
    tab = window.current
    tab.apply_edit("fill_form", {"nome": "Ada Lovelace"}, tab.editor.path)
    model = tab.search_model
    model.options["fields"] = True
    tab.set_search("Lovelace")
    wait_for(lambda: model.state == "done")
    assert any(hit.kind == "fields" and hit.rectangles() for hit in model.results)
    tab.undo()
    wait_for(lambda: model.state == "done")
    assert not model.count()


def test_incremental_batches_and_limits(window, text_pdf, tmp_path):
    target = tmp_path / "long.pdf"
    writer = PdfWriter()
    with PdfReader(text_pdf) as reader:
        for i in range(19):
            writer.add_page(reader.pages[i % 3])
        writer.write(target)
    window.open_pdf(target)
    tab = window.current
    tab.jump_to_page(12)
    model = tab.search_model
    updates = []
    model.countChanged.connect(lambda count: updates.append((model.scanned, count, model.state)))
    tab.set_search("Alpha")
    wait_for(lambda: model.state == "done", timeout=6000)
    assert (8, 8, "running") in updates and updates[-1] == (19, 19, "done")
    assert model.results[0].page() == 12 and len(model.by_page) == 19
    value = tab.editor.call("qt_search", tab.editor.path, "Alpha", [0, 1], {}, 1)
    assert value["truncated"] and len(value["results"]) == 1
