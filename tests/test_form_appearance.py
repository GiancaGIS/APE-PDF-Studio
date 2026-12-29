"""Widget values must survive screen, image and print rendering, without flattening saves."""
import io

import pymupdf
import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, FloatObject, NameObject, NullObject, NumberObject, TextStringObject
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, QTimer
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog, QMessageBox

from test_document_info import add_pdfa, add_signature
from test_gui import app, text_pdf, window
from test_pdf_forms import form_pdf
from ape_pdf_studio.core.editor import PDFEditor
from ape_pdf_studio.core.forms.form_appearance import display_copy
from ape_pdf_studio.core.documents.print_source import PrintSource
from ape_pdf_studio.ui.exports import export_page_image


def test_gui_opens_and_renders_pdf_with_invalid_metadata(window, text_pdf, tmp_path):
    writer = PdfWriter(clone_from=text_pdf)
    writer.root_object[NameObject("/Metadata")] = NullObject()
    writer.pages[0][NameObject("/Metadata")] = TextStringObject("Legacy scanner")
    source = tmp_path / "scan.pdf"
    writer.write(source)
    original = source.read_bytes()

    window.open_pdf(source)
    tab = window.current
    assert tab.editor.source == source
    assert tab.editor.security_report.findings == ("invalid_metadata",)
    assert tab.notice.isVisible() and "Lettura metadati incompleta" in tab.notice.text.text()
    assert not tab.pdf.render(0, QSize(256, 384)).isNull()
    assert "Alpha beta PDF" in tab.pdf.getAllText(0).text()

    rendered = display_copy(original)
    with PdfReader(io.BytesIO(rendered)) as reader:
        assert "/Metadata" not in reader.root_object and "/Metadata" not in reader.pages[0]
    print_source = PrintSource(source)
    try:
        with PdfReader(print_source.path()) as reader:
            assert "/Metadata" not in reader.pages[0]
    finally:
        print_source.close()
    assert source.read_bytes() == original


@pytest.mark.parametrize(("signed", "pdfa", "choice"), [
    (True, False, "Salva una copia riparata"),
    (False, False, "Salva una copia riparata"),
    (False, True, "Salva una copia riparata"),
    (True, False, "Salva con nome"),
    (True, False, "Annulla"),
])
def test_save_as_offers_metadata_repair_and_signature_warning(window, text_pdf, tmp_path, monkeypatch,
                                                              signed, pdfa, choice):
    writer = PdfWriter(clone_from=text_pdf)
    if pdfa:
        add_pdfa(writer)
        writer.pages[0][NameObject("/Metadata")] = NullObject()
    else:
        writer.root_object[NameObject("/Metadata")] = NullObject()
    if signed:
        add_signature(writer)
    source = tmp_path / "scan.pdf"
    writer.write(source)
    original = source.read_bytes()
    window.open_pdf(source)
    tab = window.current
    assert tab.editor.source == source
    assert bool(tab.editor.document_info.signatures) == signed
    destination = tmp_path / "copy.pdf"
    file_dialogs = []

    def select_path(_parent, title, proposed, *_args, **_kwargs):
        file_dialogs.append((title, proposed))
        return str(destination), ""

    original_exec = QMessageBox.exec
    prompts = []

    def select_choice(dialog):
        prompts.append((dialog.icon(), dialog.informativeText()))
        button = next(button for button in dialog.buttons() if button.text() == choice)
        QTimer.singleShot(0, button.click)
        return original_exec(dialog)

    monkeypatch.setattr(QFileDialog, "getSaveFileName", select_path)
    monkeypatch.setattr(QMessageBox, "exec", select_choice)
    window.save_as()

    icon, warning = prompts[0]
    assert icon == (QMessageBox.Icon.Warning if signed or pdfa else QMessageBox.Icon.Question)
    assert ("invalidare le firme digitali" in warning) == signed
    assert ("conformità PDF/A" in warning) == pdfa
    if choice == "Annulla":
        assert not file_dialogs and not destination.exists()
    elif choice == "Salva con nome":
        assert file_dialogs[0][0] == "Salva PDF con nome"
        assert destination.read_bytes() == original
    else:
        assert file_dialogs[0][0] == "Salva una copia riparata"
        with PdfReader(destination) as reader:
            assert len(reader.pages) == 3
            assert ("/Metadata" in reader.root_object) == pdfa
            assert "/Metadata" not in reader.pages[0]
        assert tab.editor.output_path == source
    assert source.read_bytes() == original


@pytest.mark.parametrize("rotation", (0, 90, 180, 270))
def test_static_appearance_matches_native_widget_rendering(form_pdf, rotation):
    writer = PdfWriter(clone_from=form_pdf)
    page = writer.pages[0]
    page.rotate(rotation)
    page.cropbox.lower_left = (20, 30)
    page.cropbox.upper_right = (575, 812)
    widget = next(ref.get_object() for ref in page["/Annots"] if ref.get_object().get("/T") == "riferimento")
    appearance = widget["/AP"]["/N"]
    appearance[NameObject("/Matrix")] = ArrayObject(map(FloatObject, (2, 0, 0, 0.5, 17, -8)))
    data = io.BytesIO()
    writer.write(data)
    original = data.getvalue()
    rendered = display_copy(original)
    with pymupdf.open(stream=original, filetype="pdf") as first, pymupdf.open(stream=rendered, filetype="pdf") as second:
        before, after = first[0].get_pixmap(), second[0].get_pixmap()
        assert before.width == after.width and before.height == after.height
        difference = sum(abs(x-y) for x, y in zip(before.samples, after.samples))
        assert difference / len(before.samples) < 0.2
    with PdfReader(io.BytesIO(rendered)) as reader:
        assert all(ref.get_object().get("/Subtype") != "/Widget" for ref in reader.pages[0].get("/Annots", []))
        assert "/AcroForm" not in reader.root_object


def test_qtpdf_and_image_export_show_saved_values(app, form_pdf, tmp_path):
    editor = PDFEditor(form_pdf)
    document = QPdfDocument()
    buffer = QBuffer()
    try:
        editor.fill_form({"nome": "Visible in QtPdf", "contatto": "/Email", "consenso": "/Yes"}, editor.path)
        buffer.setData(QByteArray(display_copy(editor.path.read_bytes())))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        document.load(buffer)
        assert document.status() == QPdfDocument.Status.Ready
        assert "Visible in QtPdf" in document.getAllText(0).text()
        assert "APE-DEMO-001" in document.getAllText(0).text()
        image = document.render(0, QSize(595, 842))
        assert not image.isNull()
        output = tmp_path / "form.png"
        export_page_image(document, 0, output, 72)
        assert output.stat().st_size > 1000
        with PdfReader(editor.path) as reader:
            assert reader.get_fields()["nome"]["/V"] == "Visible in QtPdf"
            assert len(reader.get_fields()) == 8
    finally:
        document.close()
        buffer.close()
        editor.close()


def test_missing_text_appearance_is_generated_only_for_display(form_pdf):
    writer = PdfWriter(clone_from=form_pdf)
    widget = next(ref.get_object() for ref in writer.pages[0]["/Annots"] if ref.get_object().get("/T") == "nome")
    widget.pop("/AP")
    widget[NameObject("/V")] = TextStringObject("Existing value without appearance")
    data = io.BytesIO()
    writer.write(data)
    original = data.getvalue()
    rendered = display_copy(original)
    with pymupdf.open(stream=rendered, filetype="pdf") as document:
        assert "Existing value without appearance" in document[0].get_text()
    with PdfReader(io.BytesIO(original)) as reader:
        original_widget = next(ref.get_object() for ref in reader.pages[0]["/Annots"] if ref.get_object().get("/T") == "nome")
        assert "/AP" not in original_widget


def test_printable_noview_fields_are_only_in_print_copy(form_pdf, tmp_path):
    writer = PdfWriter(clone_from=form_pdf)
    widget = next(ref.get_object() for ref in writer.pages[0]["/Annots"] if ref.get_object().get("/T") == "riferimento")
    widget[NameObject("/F")] = NumberObject(36)
    path = tmp_path / "hidden.pdf"
    writer.write(path)
    original = path.read_bytes()
    with pymupdf.open(stream=display_copy(original), filetype="pdf") as document:
        assert "APE-DEMO-001" not in document[0].get_text()
    source = PrintSource(path)
    try:
        for comments in (True, False):
            with pymupdf.open(source.path(comments)) as document:
                assert "APE-DEMO-001" in document[0].get_text()
        assert path.read_bytes() == original
    finally:
        source.close()
