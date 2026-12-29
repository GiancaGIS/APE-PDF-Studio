from io import BytesIO
import os

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject

from ape_pdf_studio.core.documents.attachments import extraction_suffix, validate_name
from ape_pdf_studio.core.broker_editor import BrokerEditor
from ape_pdf_studio.core.errors import PDFOperationError
from ape_pdf_studio.core.workers.rpc_validation import result
from ape_pdf_studio.core.security.policy import MAX_STREAM_BYTES
from test_metadata import metadata_pdf


def test_add_save_remove_and_history(metadata_pdf, tmp_path):
    original = metadata_pdf.read_bytes()
    item = tmp_path / "città 東京.txt"
    data = b"unique embedded test payload <script>not executable</script>"
    item.write_bytes(data)
    editor = BrokerEditor(metadata_pdf)
    try:
        start = editor.path
        editor.add_attachment(item, start)
        rows = editor.attachments()
        assert (item.name, len(data)) in rows and len(rows) == 2
        assert not list(editor._root.glob("*.attachment"))
        with pytest.raises(PDFOperationError):
            editor.remove_attachment(0, start)
        with pytest.raises(PDFOperationError):
            editor.add_attachment(item, editor.path)
        with pytest.raises(PDFOperationError):
            editor.call("add_attachment", item, item.name, editor.path)
        assert editor.attachments() == rows
        editor.rotate(0, 90)
        saved = tmp_path / "saved.pdf"
        editor.save_as(saved)
        with PdfReader(saved) as pdf:
            assert pdf.attachments[item.name] == [data] and pdf.attachments["notes.txt"]
            assert pdf.metadata.title == "Old title" and pdf.xmp_metadata
        editor.remove_attachment(editor.attachments().index((item.name, len(data))), editor.path)
        assert data not in editor.path.read_bytes()
        assert len(editor.attachments()) == 1
        editor.remove_attachment(0, editor.path)
        assert not editor.attachments() and "attachments" not in editor.security_report.findings
        assert b"untouched attachment" not in editor.path.read_bytes()
        assert editor.undo() and "attachments" in editor.security_report.findings
        assert editor.redo() and "attachments" not in editor.security_report.findings
        cleaned = tmp_path / "cleaned.pdf"
        editor.save_as(cleaned)
        with PdfReader(cleaned) as pdf:
            assert not pdf.attachments and len(pdf.pages) == 2
    finally:
        editor.close()
    assert metadata_pdf.read_bytes() == original and item.read_bytes() == data


def test_related_files_and_annotation_are_removed(tmp_path):
    writer = PdfWriter()
    page = writer.add_blank_page(400, 600)
    spec = writer.add_attachment("file.txt", b"distinct attachment contents").pdf_object.indirect_reference
    writer.root_object[NameObject("/AF")] = ArrayObject([spec])
    annotation = writer._add_object(DictionaryObject({
        NameObject("/Subtype"): NameObject("/FileAttachment"), NameObject("/FS"): spec
    }))
    popup = writer._add_object(DictionaryObject({
        NameObject("/Subtype"): NameObject("/Popup"), NameObject("/Parent"): annotation
    }))
    annotation.get_object()[NameObject("/Popup")] = popup
    page[NameObject("/Annots")] = ArrayObject([annotation, popup])
    tree = writer.root_object["/Names"]["/EmbeddedFiles"]
    leaf = DictionaryObject({NameObject("/Names"): tree.pop("/Names")})
    tree[NameObject("/Kids")] = ArrayObject([writer._add_object(leaf)])
    source = tmp_path / "nested.pdf"
    writer.write(source)
    editor = BrokerEditor(source)
    try:
        assert len(editor.attachments()) == 1
        editor.remove_attachment(0, editor.path)
        assert not editor.attachments()
        assert b"distinct attachment contents" not in editor.path.read_bytes()
        assert "attachments" not in editor.security_report.findings
    finally:
        editor.close()


def test_duplicate_embedded_names_remove_only_selected_file(tmp_path):
    source = tmp_path / "duplicate.pdf"
    writer = PdfWriter()
    writer.add_blank_page(400, 600)
    writer.add_attachment("x.txt", b"first payload")
    writer.add_attachment("x.txt", b"second payload")
    writer.write(source)
    editor = BrokerEditor(source)
    try:
        rows = editor.attachments()
        assert len(rows) == 2
        out = tmp_path / "second.txt"
        editor.extract_attachment(rows.index(("x.txt", len(b"second payload"))), out, editor.path)
        assert out.read_bytes() == b"second payload" and not editor.dirty
        editor.remove_attachment(rows.index(("x.txt", len(b"first payload"))), editor.path)
        assert b"first payload" not in editor.path.read_bytes()
        with PdfReader(editor.path) as reader:
            assert reader.attachments["x.txt"] == [b"second payload"]
        editor._stop()
        assert editor.undo() and len(editor.attachments()) == 2
        assert editor.redo() and len(editor.attachments()) == 1
    finally:
        editor.close()


def test_attachment_limits_and_encryption(tmp_path):
    source = tmp_path / "plain.pdf"
    writer = PdfWriter()
    writer.add_blank_page(400, 600)
    writer.write(source)
    item = tmp_path / "file.bin"
    with item.open("wb") as stream:
        stream.truncate(MAX_STREAM_BYTES + 1)
    editor = BrokerEditor(source)
    try:
        with pytest.raises(PDFOperationError):
            editor.add_attachment(item, editor.path)
        assert not editor.dirty and not editor.attachments()
        item.write_bytes(b"abc")
        editor.add_attachment(item, editor.path)
        assert editor.undo() and "attachments" not in editor.security_report.findings
        assert editor.redo() and "attachments" in editor.security_report.findings
    finally:
        editor.close()
    writer.encrypt("", "owner")
    protected = tmp_path / "protected.pdf"
    writer.write(protected)
    editor = BrokerEditor(protected)
    try:
        with pytest.raises(PDFOperationError):
            editor.extract_attachment(0, tmp_path / "refused.txt", editor.path)
        with pytest.raises(PDFOperationError):
            editor.add_attachment(item, editor.path)
        with pytest.raises(PDFOperationError):
            editor.remove_attachment(0, editor.path)
        assert not editor.dirty
    finally:
        editor.close()


@pytest.mark.parametrize("value", ["", "../file", "C:\\file", "bad\u202etxt", "a" * 256, "file:stream"])
def test_attachment_name_validation(value):
    with pytest.raises(PDFOperationError):
        validate_name(value)


@pytest.mark.parametrize("rows", [[("a", True)], [("test", -1)], [("test", MAX_STREAM_BYTES+1)],
                                  [("a\u202eb", 1)], [("x", 0)] * 1001, [("x", 0, "data")]])
def test_invalid_attachment_ipc(rows):
    with pytest.raises(ValueError):
        result("attachments", rows)


@pytest.mark.parametrize("name", [
    "file.exe", "FILE.ExE", "note.exe.txt", "a.txt.cmd", "run.ps1", "boot.bat", "go.lnk", "goto.url",
    "setup.msi", "a.js", "run.sh", "run.py", "sample.html", "page.svg", "doc.docm", "zip.zip",
    "archive.7z", "document.docx", "image.iso", "bad", "file\u202etxt.pdf", "abc.txt ", "x.txt.",
    "script.exe:note.txt", "CON.txt", "COM1.png", ".hidden.txt", "../test.pdf", r"dir\secret.txt",
])
def test_extraction_rejects_unsafe_names(name):
    assert extraction_suffix(name) is None


@pytest.mark.parametrize("value", [True, -1, 0, MAX_STREAM_BYTES+1, "x", None])
def test_worker_extraction_result_is_bounded(value):
    with pytest.raises(ValueError):
        result("extract_attachment", value)


def test_extract_is_atomic_preserves_revision_and_requires_new_file(metadata_pdf, tmp_path):
    from ape_pdf_studio.core.security.provenance import read_zone
    before = metadata_pdf.read_bytes()
    editor = BrokerEditor(metadata_pdf)
    try:
        original = editor.path
        destination = tmp_path / "città 東京.TXT"
        editor.extract_attachment(0, destination, original)
        assert destination.read_bytes() == b"untouched attachment"
        if os.name == "nt":
            assert read_zone(destination) == 3
        assert editor.path == original and not editor.dirty and not editor.can_undo
        destination.write_bytes(b"keep")
        for path in (destination, metadata_pdf, tmp_path/"x.exe", tmp_path/"x.pdf", tmp_path/"x:stream.txt"):
            with pytest.raises(PDFOperationError):
                editor.extract_attachment(0, path, original)
        assert destination.read_bytes() == b"keep"
        assert not (tmp_path/"x.exe").exists() and not (tmp_path/"x.pdf").exists()
        with pytest.raises(PDFOperationError):
            editor.call("extract_attachment", 0, tmp_path/"outside.extracted", original, ".txt")
        assert not (tmp_path/"outside.extracted").exists()
        editor.rotate(0, 90)
        for index, rev in ((0, original), (True, editor.path), (2, editor.path)):
            with pytest.raises(PDFOperationError):
                editor.extract_attachment(index, tmp_path/"bad.txt", rev)
        assert not (tmp_path/"bad.txt").exists()
        assert not list(editor._root.glob("*.extracted"))
    finally:
        editor.close()
    assert metadata_pdf.read_bytes() == before


def test_extract_only_allowed_content_including_compressed_files(tmp_path):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    pdf = PdfWriter()
    pdf.add_blank_page(220, 310)
    plain = BytesIO()
    pdf.write(plain)
    from pypdf.actions import JavaScript
    pdf.add_open_action(JavaScript("void(0)"))
    active = BytesIO()
    pdf.write(active)
    good = {"report.pdf": plain.getvalue(), "note.txt": "Città 東京".encode()}
    for extension in ("png", "jpg"):
        image = QImage(10, 10, QImage.Format.Format_RGB32)
        image.fill(0xff336699)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        assert image.save(buffer, extension.upper())
        good["image." + extension] = bytes(buffer.data())
    unsafe = {"file.exe": b"text", "bad.txt": b"MZtest", "bad.pdf": b"MZ%PDF-1.7",
              "bad.jpg": good["image.png"], "bad.png": b"not an image", "bad2.txt": b"\x7fELF",
              "active.pdf": active.getvalue(), "script.txt": b"#!/bin/sh", "binary.txt": b"PK\x03\x04",
              "alias.txt": b"plain", "invoice.exe.txt": b"plain", "mime.txt": b"plain"}
    writer = PdfWriter()
    writer.add_blank_page(200, 300)
    for name, data in {**good, **unsafe}.items():
        spec = writer.add_attachment(name, data).pdf_object
        if name == "note.txt":
            stream = spec["/EF"]["/F"].flate_encode()
            spec["/EF"][NameObject("/F")] = writer._add_object(stream)
        if name == "alias.txt":
            from pypdf.generic import TextStringObject
            spec[NameObject("/UF")] = TextStringObject("alias.txt")
            spec[NameObject("/F")] = TextStringObject("alias.exe")
        if name == "mime.txt":
            spec["/EF"]["/F"][NameObject("/Subtype")] = NameObject("/application/x-msdownload")
    source = tmp_path / "input.pdf"
    writer.write(source)
    editor = BrokerEditor(source)
    try:
        rows = editor.attachments()
        assert len(rows) == len(good) + len(unsafe)
        for i, (name, _) in enumerate(rows):
            if name in good:
                editor.extract_attachment(i, tmp_path / name, editor.path)
                assert (tmp_path / name).read_bytes() == good[name]
            else:
                path = tmp_path / ("renamed.txt" if name.endswith(".exe") else name)
                with pytest.raises(PDFOperationError):
                    editor.extract_attachment(i, path, editor.path)
                assert not path.exists()
        assert not editor.dirty and not list(editor._root.glob("*.extracted"))
    finally:
        editor.close()


def test_extract_does_not_replace_late_file_or_leave_temporary_files(metadata_pdf, tmp_path, monkeypatch):
    from ape_pdf_studio.core.security import provenance
    editor = BrokerEditor(metadata_pdf)
    target = tmp_path / "output.txt"
    def occupy(*args, **kwargs):
        target.write_bytes(b"already here")
    monkeypatch.setattr(provenance, "propagate_zone", occupy)
    try:
        with pytest.raises(PDFOperationError):
            editor.extract_attachment(0, target, editor.path)
        assert target.read_bytes() == b"already here"
        assert not list(tmp_path.glob(".ape_*.tmp")) and not list(editor._root.glob("*.extracted"))
        assert not editor.dirty
    finally:
        editor.close()


def test_extract_rejects_oversized_decoded_stream(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(220, 310)
    spec = writer.add_attachment("large.txt", b"a" * (MAX_STREAM_BYTES + 1)).pdf_object
    stream = spec["/EF"]["/F"]
    # Replace the original object so only the compressed version is written.
    writer._replace_object(stream.indirect_reference, stream.flate_encode())
    source = tmp_path / "input.pdf"
    writer.write(source)
    assert source.stat().st_size < 100000
    editor = BrokerEditor(source)
    try:
        assert editor.attachments()[0][0] == "large.txt"
        with pytest.raises(PDFOperationError):
            editor.extract_attachment(0, tmp_path / "large.txt", editor.path)
        assert not (tmp_path / "large.txt").exists()
        assert not list(editor._root.glob("*.extracted")) and not editor.dirty
    finally:
        editor.close()
