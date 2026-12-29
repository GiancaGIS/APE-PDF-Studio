"""Manage embedded files. Extraction requires consent and never opens a file."""
from PySide6.QtCore import Qt, QLocale
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ...core.documents.attachments import extraction_suffix
from ...core.errors import PDFOperationError
from ...core.localization import tr
from ...core.user_paths import user_path
from .document_tools import EditProgress
from ..icons import icon


class AttachmentsDialog(QDialog):
    def __init__(self, tab, parent):
        super().__init__(parent)
        self.tab = tab
        self.setWindowTitle(tr("Allegati PDF"))
        self.resize(600, 390)
        layout = QVBoxLayout(self)
        help_text = tr("Puoi allegare file fino a 32 MiB ciascuno. L’apertura e l’esecuzione restano disabilitate.")
        info = tab.editor.document_info
        if info.signatures or info.pdfa:
            help_text += "\n" + tr("Le modifiche possono invalidare le firme e la conformità PDF/A.")
        help_label = QLabel(help_text)
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        self.files = QTreeWidget()
        self.files.setRootIsDecorated(False)
        self.files.setHeaderLabels([tr("Nome file"), tr("Spazio nel PDF")])
        self.files.header().setStretchLastSection(False)
        self.files.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.files.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.files.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        layout.addWidget(self.files, 1)
        self.empty = QLabel(tr("Nessun allegato"))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setObjectName("MetadataFeedback")
        layout.addWidget(self.feedback)
        hint = QLabel(tr("Usa Salva per conservare le modifiche o Ctrl+Z per annullarle dopo la chiusura."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QHBoxLayout()
        self.add = QPushButton(icon("plus"), tr("Aggiungi file…"))
        self.add.clicked.connect(self._add)
        self.extract = QPushButton(icon("extract"), tr("Estrai…"))
        self.extract.clicked.connect(self._extract)
        self.remove = QPushButton(icon("delete"), tr("Rimuovi"))
        self.remove.clicked.connect(self._remove)
        self.files.itemSelectionChanged.connect(self._selection_changed)
        self._selection_changed()
        close = QPushButton(tr("Chiudi"))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        buttons.addWidget(self.add)
        buttons.addWidget(self.extract)
        buttons.addWidget(self.remove)
        buttons.addStretch()
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def _execute(self, method, *args):
        progress = EditProgress(self.tab.editor, method, args, self)
        try:
            return progress.execute()
        finally:
            progress.deleteLater()

    def refresh(self):
        revision = self.tab.editor.path
        rows = self._execute("attachments")
        self.revision = revision
        self.files.clear()
        for name, size in rows:
            QTreeWidgetItem(self.files, [name, QLocale().formattedDataSize(size)])
        self.empty.setVisible(not rows)
        self.files.setVisible(bool(rows))
        self._selection_changed()

    def _selection_changed(self):
        selected = self.files.selectedItems()
        self.remove.setEnabled(bool(selected))
        allowed = bool(selected and extraction_suffix(selected[0].text(0)))
        self.extract.setEnabled(allowed)
        if selected and not allowed:
            self.feedback.setText(tr("Estrazione bloccata. Nome, formato o contenuto dell’allegato non consentito."))
        else:
            self.feedback.setText(tr("Puoi estrarre solo PDF, TXT UTF-8, PNG e JPEG dopo la conferma e i controlli sul contenuto."))

    def _extract(self):
        selected = self.files.selectedItems()
        if not selected:
            return
        name = selected[0].text(0)
        suffix = extraction_suffix(name)
        if not suffix:
            return
        index = self.files.indexOfTopLevelItem(selected[0])
        revision = self.revision
        title = tr("Estrai allegato")
        question = tr("Estrarre «{0}»?\n\nGli allegati possono contenere file dannosi. Procedi solo se conosci e ritieni affidabile la fonte. Il file verrà salvato senza essere aperto.", name)
        if not self.parent()._confirm_pdf_content(title, question, warning=True):
            return
        suggested = self.tab.editor.source.with_name(name)
        destination, _ = QFileDialog.getSaveFileName(
            self, title, str(suggested), f"{suffix[1:].upper()} (*{suffix})",
            options=QFileDialog.Option.DontConfirmOverwrite)
        if not destination:
            return
        path = user_path(destination)
        if not path.suffix:
            path = path.with_suffix(suffix)
        if extraction_suffix(path.name) != suffix:
            QMessageBox.warning(self, title, tr("Mantieni l’estensione originale dell’allegato."))
            return
        try:
            self._execute("extract_attachment", index, path, revision)
        except PDFOperationError as exc:
            QMessageBox.warning(self, title, str(exc))
            if revision != self.tab.editor.path:
                self.reject()
            return
        self.feedback.setText(tr("Allegato salvato in «{0}».", str(path)))

    def _edit(self, method, value):
        try:
            self._execute(method, value, self.revision)
            self.tab._reload(self.tab.page)
            self.tab.changed.emit()
            self.refresh()
        except PDFOperationError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            if self.revision != self.tab.editor.path:
                self.reject()

    def _add(self):
        source, _ = QFileDialog.getOpenFileName(self, tr("Aggiungi file…"))
        if source:
            self._edit("add_attachment", source)

    def _remove(self):
        selected = self.files.selectedItems()
        if not selected:
            return
        index = self.files.indexOfTopLevelItem(selected[0])
        question = tr("Rimuovere «{0}» dal PDF?", selected[0].text(0))
        if self.parent()._confirm_pdf_content(self.windowTitle(), question):
            self._edit("remove_attachment", index)
