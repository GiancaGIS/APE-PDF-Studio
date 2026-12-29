import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject

from test_gui import text_pdf
from test_image_signature import signature_image
from ape_pdf_studio.core.broker_editor import BrokerEditor
from ape_pdf_studio.core.errors import PDFOperationError
from ape_pdf_studio.core.workers.rpc_validation import result


def test_batch_pages_and_outlines(text_pdf):
    editor = BrokerEditor(text_pdf)
    try:
        initial = editor.path
        editor.organize_pages("move", [0, 2], 3, initial)
        with PdfReader(editor.path) as reader:
            assert "page 2" in reader.pages[0].extract_text()
            assert reader.get_destination_page_number(reader.outline[0]) == 1
        with pytest.raises(PDFOperationError):
            editor.organize_pages("duplicate", [0], 0, initial)
        editor.organize_pages("duplicate", [0, 1], 2, editor.path)
        assert editor.metadata().page_count == 5
        editor.organize_pages("delete", [0, 3], 0, editor.path)
        assert editor.metadata().page_count == 3
        editor.insert_pages(text_pdf, [1], 0, editor.path)
        editor.organize_pages("right", [0, 2], 0, editor.path)
        editor.update_bookmarks([(0, "One", 0), (1, "Two", 1)], editor.path)
        editor.number_pages(5, 1, True, 12, editor.path)
        with PdfReader(editor.path) as reader:
            assert len(reader.pages) == 4 and reader.pages[0].rotation == 90
            assert "5 / 8" in reader.pages[0].extract_text()
            assert reader.outline[1][0].title == "Two"
        previous = editor.path
        for args in [("delete", list(range(4))), ("move", [True]), ("left", [1, 1])]:
            with pytest.raises(PDFOperationError):
                editor.organize_pages(*args, 0, previous)
        assert editor.path == previous
        assert editor.undo() and editor.redo() and editor.path == previous
        for rows in [[(1, "orphan", 0)], [(0, "missing", 8)], [(0, "", 0)]]:
            with pytest.raises(PDFOperationError):
                editor.update_bookmarks(rows, previous)
        with pytest.raises(PDFOperationError):
            editor.number_pages(1, 0, None, 10, previous)
        assert editor.path == previous
    finally:
        editor.close()


def test_create_edit_and_stamp(signature_image, tmp_path):
    source = signature_image()
    output = tmp_path / "created.pdf"
    BrokerEditor.create_from_images([source, source], output)
    editor = BrokerEditor(output)
    try:
        bounds = editor.pictures(0)[0]
        for rect in [[0, 0, float("nan"), 100], [-1, 0, 30, 40], [0, 0, 9000, 10]]:
            with pytest.raises(PDFOperationError):
                editor.edit_picture(0, 0, rect, 90, None, editor.path)
        assert not editor.dirty
        editor.edit_picture(0, 0, [10, 20, 90, 180], 90, None, editor.path)
        assert editor.pictures(0)[0] == pytest.approx((10,20,90,180), abs=.01)
        assert editor.pictures(1)[0] == bounds
        editor.edit_picture(0, 0, [10, 20, 90, 180], 0, signature_image("jpg"), editor.path)
        editor.edit_picture(0, 0, None, 0, None, editor.path)
        assert editor.pictures(0) == [] and editor.pictures(1)[0] == bounds
        editor.undo()
        asset = editor.prepare_stamp("APPROVATO", [10, 130, 45])
        editor.insert_signature(0, asset["asset"], [15, 15, 210, 80], editor.path)
        editor.release_signature(asset["asset"])
        with PdfReader(editor.path) as reader:
            assert "APPROVATO" in reader.pages[0].extract_text()
    finally:
        editor.close()


def test_reject_invalid_image_and_protocol(tmp_path):
    source = tmp_path / "bad.png"
    source.write_bytes(b"bad")
    output = tmp_path / "target.pdf"
    output.write_bytes(b"unchanged")
    with pytest.raises(PDFOperationError):
        BrokerEditor.create_from_images([source], output)
    assert output.read_bytes() == b"unchanged"
    for value in [[(0,0,float("inf"),3)], [(5,0,1,1)], [True]]:
        with pytest.raises(ValueError):
            result("pictures", value)


def test_shared_stream_edit_only_changes_selected_page(tmp_path, signature_image):
    original = tmp_path / "source.pdf"
    shared = tmp_path / "shared.pdf"
    image = signature_image()
    BrokerEditor.create_from_images([image, image], original)
    with PdfReader(original) as reader:
        writer = PdfWriter(clone_from=reader)
        writer.pages[1][NameObject("/Contents")] = writer.pages[0].raw_get("/Contents")
        writer.write(shared)
    editor = BrokerEditor(shared)
    try:
        bounds = editor.pictures(1)
        assert bounds and bounds == editor.pictures(0)
        editor.edit_picture(0, 0, None, 0, None, editor.path)
        assert not editor.pictures(0)
        assert editor.pictures(1) == bounds
        editor.undo()
        asset = editor.prepare_signature(image)
        editor.insert_signature(0, asset["asset"], [20, 20, 180, 100], editor.path)
        editor.release_signature(asset["asset"])
        assert len(editor.pictures(0)) == 2
        assert editor.pictures(1) == bounds
    finally:
        editor.close()
