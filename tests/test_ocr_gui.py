"""Verify Qt search/selection after OCR and real subprocess cancellation."""
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QMessageBox
import pytest

from test_gui import app, text_pdf, window, wait_for
from test_ocr import scan_pdf, tessdata, localized_scan
from ape_pdf_studio.ui.dialogs.ocr import OcrDialog, OcrJob


def test_ocr_dialog_validates_ranges(app, monkeypatch):
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[2]))
    dialog = OcrDialog(1, 4)
    assert dialog.language.currentData() == "ita+eng"
    assert {dialog.language.itemData(i) for i in range(dialog.language.count())} == {
        "ita+eng", "ita", "eng", "spa", "fra", "spa+eng", "fra+eng"}
    dialog.scope.setCurrentIndex(2)
    dialog.range.setText("5")
    dialog.accept()
    assert errors and not dialog.result()
    dialog.range.setText("1,3-4")
    dialog.accept()
    assert dialog.pages == [0, 2, 3] and dialog.result()
    dialog.deleteLater()


@pytest.mark.parametrize("language", ("spa", "fra"))
def test_isolated_job_recognizes_new_languages(app, localized_scan, language, tmp_path):
    from pypdf import PdfReader
    source, models, expected = localized_scan
    original = source.read_bytes()
    job = OcrJob(source, language=language, cache_dir=models, download=False)
    results, errors, done = [], [], []
    def completed(path, _result):
        with PdfReader(path) as reader:
            results.append(reader.pages[0].extract_text())
    job.succeeded.connect(completed)
    job.failed.connect(errors.append)
    job.finished.connect(lambda: done.append(True))
    job.start()
    wait_for(lambda: done, timeout=30000)
    assert not errors, errors
    # Invisible glyph positions can give pypdf different word spacing.
    assert results and "".join(expected.split()) in "".join(results[0].split())
    assert source.read_bytes() == original
    assert not job.snapshot.parent.exists()
    job.deleteLater()


def test_gui_ocr_search_selection_save_undo_and_redo(app, window, scan_pdf, tessdata, tmp_path, monkeypatch):
    import ape_pdf_studio.ui.main_window as module
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))
    monkeypatch.setattr(OcrDialog, "exec", lambda self: (self.accept(), self.result())[1])
    monkeypatch.setattr(module, "OcrJob", lambda *args, **kwargs: OcrJob(*args, cache_dir=tessdata, **kwargs))
    window.open_pdf(scan_pdf)
    tab = window.current
    wait_for(lambda: tab.count == 3)
    assert not tab.pdf.getAllText(0).text().strip()
    assert window.a_ocr.isEnabled()
    window.recognize_text()
    assert window._ocr_job is not None
    assert not window.a_ocr.isEnabled()
    window.close_tab(window.tabs.indexOf(tab))
    assert window.tabs.indexOf(tab) >= 0
    wait_for(lambda: window._ocr_job is None, timeout=30000)
    assert messages and tab.editor.dirty
    assert "Documento italiano" in tab.pdf.getAllText(0).text()
    tab.viewer.select_page_text(0)
    assert tab.viewer.has_selection
    tab.viewer.copy_selection()
    assert "English searchable" in app.clipboard().text()
    tab.set_search("Documento")
    wait_for(lambda: tab.search_model.count() > 0)
    saved = tmp_path / "saved.pdf"
    tab.editor.save_as(saved)
    window.undo()
    wait_for(lambda: not tab.pdf.getAllText(0).text().strip())
    window.redo()
    wait_for(lambda: "English searchable" in tab.pdf.getAllText(0).text())


def test_job_cancellation_discards_result_and_cleans_temp(app, scan_pdf, tessdata):
    job = OcrJob(scan_pdf, cache_dir=tessdata, download=False)
    completed, cancelled, succeeded = [], [], []
    job.progress.connect(lambda *_: job.cancel())
    job.cancelled.connect(lambda: cancelled.append(True))
    job.succeeded.connect(lambda *_: succeeded.append(True))
    job.finished.connect(lambda: completed.append(True))
    job.start()
    wait_for(lambda: completed, timeout=30000)
    assert cancelled and not succeeded
    assert job.process.state() == QProcess.ProcessState.NotRunning
    assert not job.snapshot.parent.exists()
    job.deleteLater()


def test_job_failed_start_reports_error_and_cleans_temp(app, scan_pdf, monkeypatch):
    import ape_pdf_studio.ui.dialogs.ocr as module
    monkeypatch.setattr(module, "worker_command", lambda *_: ["C:/missing-python-for-ocr-test/python.exe"])
    job = OcrJob(scan_pdf)
    errors, completed = [], []
    job.failed.connect(errors.append)
    job.finished.connect(lambda: completed.append(True))
    job.start()
    wait_for(lambda: completed)
    assert errors and "avviare" in errors[0]
    assert not job.snapshot.parent.exists()
    job.deleteLater()


def test_temporary_search_ocr_does_not_edit_document(window, scan_pdf, tessdata, monkeypatch):
    import ape_pdf_studio.ui.main_window as module
    monkeypatch.setattr(OcrDialog, "exec", lambda self: (self.accept(), self.result())[1])
    monkeypatch.setattr(module, "OcrJob", lambda *args, **kwargs: OcrJob(*args, cache_dir=tessdata, **kwargs))
    original = scan_pdf.read_bytes()
    window.open_pdf(scan_pdf)
    tab = window.current
    revision = tab.editor.path
    window.focus_search()
    window.search.setText("Documento")
    wait_for(lambda: tab.search_model.state == "done")
    assert 0 in tab.search_model.empty_pages
    window.recognize_text(temporary=True)
    wait_for(lambda: window._ocr_job is None, timeout=30000)
    wait_for(lambda: tab.search_model.state == "done")
    copy = tab.search_model.ocr_source
    assert copy and copy.exists()
    assert 0 in tab.search_model.by_page and tab.search_model.resultsOnPage(0)[0].rectangles()
    assert tab.editor.path == revision and not tab.dirty and not tab.pdf.getAllText(0).text().strip()
    window.close_search()
    assert not copy.exists() and scan_pdf.read_bytes() == original
