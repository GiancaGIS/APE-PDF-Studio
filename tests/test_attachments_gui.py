from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

from test_gui import app, text_pdf, window, wait_for
from ape_pdf_studio.ui.dialogs.attachments_dialog import AttachmentsDialog


def test_file_action_and_notice_manage_embedded_files(window, monkeypatch, tmp_path):
    tab = window.current
    source = tmp_path / "allegato.txt"
    source.write_bytes(b"test")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(source), ""))
    visits = []

    def manage(dialog):
        visits.append(dialog.files.topLevelItemCount())
        dialog.show()
        dialog.resize(425, 300)
        if len(visits) == 1:
            assert dialog.empty.isVisible() and not dialog.remove.isEnabled()
            dialog.add.click()
            assert dialog.files.isVisible()
            assert dialog.files.topLevelItem(0).text(0) == source.name
        else:
            dialog.files.setCurrentItem(dialog.files.topLevelItem(0))
            assert dialog.remove.isEnabled()
            monkeypatch.setattr(window, "_confirm_pdf_content", lambda *a: False)
            dialog.remove.click()
            assert dialog.files.topLevelItemCount() == 1
            monkeypatch.setattr(window, "_confirm_pdf_content", lambda *a: True)
            dialog.remove.click()
            assert dialog.empty.isVisible() and not dialog.remove.isEnabled()
        dialog.accept()
        return 1

    monkeypatch.setattr(AttachmentsDialog, "exec", manage)
    window.a_attachments.trigger()
    wait_for(lambda: tab.notice.attachments_button.isVisible())
    assert tab.dirty and tab.editor.attachments() == [(source.name, 4)]
    tab.notice.attachments_button.click()
    assert visits == [0, 1]
    assert not tab.editor.attachments() and not tab.notice.attachments_button.isVisible()
    window.a_undo.trigger()
    wait_for(lambda: tab.notice.attachments_button.isVisible())
    window.a_redo.trigger()
    assert not tab.notice.attachments_button.isVisible()


def test_extract_requires_each_confirmation_and_never_opens_file(window, monkeypatch, tmp_path):
    tab = window.current
    for name in ("notes.txt", "setup.exe"):
        source = tmp_path / name
        source.write_bytes(b"sample")
        tab.apply_edit("add_attachment", source, tab.editor.path)
    revision = tab.editor.path
    dialog = AttachmentsDialog(tab, window)
    dialog.refresh()
    dialog.show()
    events = []
    answers = iter([QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes,
                    QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Yes])
    destinations = iter(["", str(tmp_path / "renamed.exe"), str(tmp_path / "safe.txt")])

    def warning(box):
        events.append("warning")
        assert box.icon() == QMessageBox.Icon.Warning
        assert box.textFormat() == Qt.TextFormat.PlainText
        assert "notes.txt" in box.text()
        assert box.defaultButton() == box.button(QMessageBox.StandardButton.No)
        assert box.escapeButton() == box.defaultButton()
        return next(answers)

    def save(*args, **kwargs):
        events.append("save")
        assert args[2].endswith("notes.txt")
        return next(destinations), ""

    monkeypatch.setattr(QMessageBox, "exec", warning)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", save)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: events.append("blocked"))
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda *args: events.append("opened"))
    try:
        rows = {dialog.files.topLevelItem(i).text(0): dialog.files.topLevelItem(i) for i in range(2)}
        dialog.files.setCurrentItem(rows["setup.exe"])
        assert not dialog.extract.isEnabled() and dialog.remove.isEnabled()
        dialog._extract()
        assert events == []
        dialog.files.setCurrentItem(rows["notes.txt"])
        assert dialog.extract.isEnabled()
        dialog.extract.click()
        assert events == ["warning"]
        dialog.extract.click()
        assert events == ["warning", "warning", "save"]
        dialog.extract.click()
        assert events[-3:] == ["warning", "save", "blocked"] and not (tmp_path / "renamed.exe").exists()
        dialog.extract.click()
        assert events[-2:] == ["warning", "save"] and "opened" not in events
        assert (tmp_path / "safe.txt").read_bytes() == b"sample"
        assert "safe.txt" in dialog.feedback.text()
        assert tab.editor.path == revision and dialog.files.topLevelItemCount() == 2
    finally:
        dialog.close()
        dialog.deleteLater()
