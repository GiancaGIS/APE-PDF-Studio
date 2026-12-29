"""Per-document viewer, thumbnails, bookmarks and navigation."""
from __future__ import annotations
from ...core.localization import tr

from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMargins, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtPdf import QPdfBookmarkModel, QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLabel,
    QListView,
    QSplitter,
    QStyledItemDelegate,
    QTabWidget,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ...core.broker_editor import BrokerEditor as PDFEditor
from ...core.errors import PDFOperationError
from .remote_pdf import RemoteDocument, RemoteBookmarks, RemoteSearch
from .pdf_view import TextPdfView
from .thumbnails import ThumbnailList
from .document_notice import DocumentNotice
from ..dialogs.signature_dialogs import SignatureSummaryDialog
from ..dialogs.properties_dialog import PropertiesDialog
from ..theme import theme_color
from ..forms.inline_forms import InlineForms
from .inline_text import InlineText
from ..forms.form_designer import FormDesigner
from ..drawing.ink import InkController
from .image_signature import SignatureController
from .measurements import Measurements


class SearchResultDelegate(QStyledItemDelegate):
    """Paint plain PDF excerpts without interpreting document text as HTML."""
    def paint(self, painter, option, index):
        from PySide6.QtGui import QFont, QFontMetrics
        from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
        model = index.model()
        link = model.resultAtIndex(index.row())
        page_hits = model.resultsOnPage(link.page())
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        styled.text = ""
        option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, option.widget)
        painter.save()
        painter.setClipRect(option.rect)
        rect = option.rect.adjusted(8, 4, -8, -4)
        bold = QFont(option.font)
        bold.setBold(True)
        metrics = QFontMetrics(bold)
        line = metrics.height() + 3
        if link is page_hits[0]:
            painter.setFont(bold)
            painter.setPen(QColor(theme_color("accent")))
            painter.drawText(rect, Qt.AlignmentFlag.AlignLeft, tr("Pagina {0} · {1}", link.page()+1, len(page_hits)))
            rect.setTop(rect.top()+line)
        painter.setPen(QColor(theme_color("muted")))
        painter.setFont(option.font)
        labels = {"notes": tr("Nota"), "fields": tr("Modulo"), "bookmarks": tr("Segnalibro")}
        before = labels.get(link.kind) or " ".join(link.contextBefore().split())
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft,
                         option.fontMetrics.elidedText(before, Qt.TextElideMode.ElideLeft, rect.width()))
        rect.setTop(rect.top()+line)
        painter.setPen(QColor(theme_color("text")))
        painter.setFont(bold)
        match = metrics.elidedText(" ".join(link.match.split()), Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft, match)
        rect.setLeft(rect.left()+metrics.horizontalAdvance(match)+4)
        if rect.width() > 0:
            painter.setFont(option.font)
            painter.drawText(rect, Qt.AlignmentFlag.AlignLeft, option.fontMetrics.elidedText(
                " ".join(link.contextAfter().split()), Qt.TextElideMode.ElideRight, rect.width()))
        painter.restore()

    def sizeHint(self, option, index):
        model = index.model()
        link = model.resultAtIndex(index.row())
        first = link is model.resultsOnPage(link.page())[0]
        return QSize(140, (option.fontMetrics.height()+4)*(3 if first else 2)+10)


class DocumentTab(QWidget):
    changed = Signal()
    page_changed = Signal(int, int)
    search_changed = Signal(int, int)
    selection_changed = Signal(bool)
    message = Signal(str)
    markup_requested = Signal(str)

    def __init__(self, filename: Path, parent: QWidget | None = None, password: str | None = None):
        super().__init__(parent)
        try:
            self.editor = PDFEditor(filename, password=password)
        except Exception:
            self.deleteLater()
            raise
        self._load_path = None
        self._selected_search = -1
        self._initializing = False
        self._pending_page: int | None = None
        self._query = ""
        self._search_open = False
        self.links_enabled = False
        self.links = {}
        self.form_fields = ()

        self.pdf = RemoteDocument(self.editor, self)
        self._buffer = QBuffer(self)
        if password is not None:
            self.pdf.setPassword(password)
        self.search_model = RemoteSearch(self)
        self.search_model.setDocument(self.pdf)
        self.search_model.countChanged.connect(self._on_search_updated)
        self.search_group = None
        self._auto_select = True
        self.bookmark_model = RemoteBookmarks(self)
        self.bookmark_model.setDocument(self.pdf)

        self.viewer = TextPdfView(self)
        self.viewer.editable = not self.editor.encrypted
        self.viewer.selection_changed.connect(self.selection_changed)
        self.viewer.message.connect(self.message)
        self.viewer.markup_requested.connect(self.markup_requested)
        self.viewer.setDocument(self.pdf)
        self.viewer.setSearchModel(self.search_model)
        self.viewer.setPageMode(QPdfView.PageMode.MultiPage)
        self.viewer.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.viewer.setPageSpacing(24)
        self.viewer.setDocumentMargins(QMargins(32, 24, 32, 24))
        self.viewer.pageNavigator().currentPageChanged.connect(self._on_page_changed)

        self.thumbs = ThumbnailList(self.pdf, self)
        self._thumb_cache = self.thumbs.cache
        self.thumbs.currentRowChanged.connect(self.jump_to_page)

        self.bookmarks = QTreeView()
        self.bookmarks.setModel(self.bookmark_model)
        self.bookmarks.setHeaderHidden(True)
        self.bookmarks.clicked.connect(self._bookmark_clicked)

        self.results = QListView()
        self.results.setModel(self.search_model)
        self.results.setItemDelegate(SearchResultDelegate(self.results))
        self.results.clicked.connect(lambda index: self.select_result(index.row()))
        self.results.setWordWrap(True)
        self.results.setSpacing(6)
        self.sidebar = QTabWidget()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.addTab(self.thumbs, tr("Pagine"))
        self.sidebar.addTab(self.bookmarks, tr("Indice"))
        self.sidebar.addTab(self.results, tr("Ricerca"))
        self.sidebar.setMinimumWidth(180)
        self.sidebar.currentChanged.connect(lambda _: self._schedule_thumbnails())

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.viewer)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([200, 1000])

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.notice = DocumentNotice(self.editor, self)
        self.notice.details_requested.connect(self.show_properties)
        self.notice.signatures_requested.connect(self.show_signatures)
        root.addWidget(self.notice)
        root.addWidget(self.splitter, 1)
        self.inline_form = InlineForms(self.viewer, lambda: self.editor.path, self._commit_inline_form)
        self.viewer.inline_form = self.inline_form
        self.inline_form.changed.connect(self.changed)
        self.viewer.form_requested.connect(lambda name: self.inline_form.start(
            name, self.viewer._interaction_start, clicked=True))
        self.form_designer = FormDesigner(self)
        self.splitter.addWidget(self.form_designer)
        self.splitter.setStretchFactor(2,0)
        self.form_designer.state_changed.connect(self.changed)
        self.inline_text = InlineText(self)
        self.viewer.inline_text = self.inline_text
        self.inline_text.changed.connect(self.changed)
        self.ink = InkController(self)
        self.viewer.ink = self.ink
        root.insertWidget(1, self.ink.bar)
        self.signature = SignatureController(self)
        self.viewer.signature = self.signature
        root.insertWidget(1, self.signature.bar)
        self.measurements = Measurements(self)
        self.viewer.measurements = self.measurements
        root.insertWidget(1, self.measurements.bar)
        self.pdf.statusChanged.connect(self._on_pdf_status)
        try:
            self._reload(0)
        except Exception:
            self.close_document()
            self.deleteLater()
            raise

    @property
    def title(self) -> str:
        return self.editor.output_path.name + (" *" if self.dirty else "")

    @property
    def dirty(self):
        return self.editor.dirty or self.inline_form.dirty or self.inline_text.dirty or self.ink.dirty or self.signature.dirty

    def _commit_inline_form(self, values, revision):
        self.apply_edit("fill_form", values, revision)
        return self.editor.path

    def finish_form(self, when_ready=None):
        return self.inline_text.finish(when_ready) and self.inline_form.finish() and self.ink.finish() and self.signature.finish()

    def publish_text_revision(self, page):
        self._load_path = self.editor.path
        self.viewer.set_vector_source(self._load_path, self.pdf.password())
        self.pdf.adopt_content_revision(self._load_path)
        self.measurements.document_changed()
        self.thumbs.refresh_content(page)
        self._selected_search = -1
        self.viewer.setCurrentSearchResultIndex(-1)
        self.search_model.setSearchString(self._query)
        self.changed.emit()

    @property
    def page(self) -> int:
        return max(0, self.viewer.pageNavigator().currentPage())

    @property
    def count(self) -> int:
        return self.pdf.pageCount()

    def _reload(self, target_page: int) -> None:
        self.signature.document_changed()
        self.inline_text.document_changed()
        self.inline_form.cancel()
        self.links, self.form_fields = self.editor.interactions()
        self.viewer.links = self.links
        self.viewer.form_fields = self.form_fields
        self.viewer._interaction_click = None
        self.form_designer.document_changed()
        self.notice.form_count = len(self.form_fields)
        self.notice.links_enabled = self.links_enabled
        self.notice.refresh()
        self.viewer.notes = self.editor.notes()
        self.ink.document_changed()
        self.measurements.document_changed()
        self._pending_page = target_page
        self._initializing = True
        self._thumb_cache.clear()
        self._load_path = self.editor.path
        self._selected_search = -1
        self.search_model.setSearchString("")
        self.viewer.setCurrentSearchResultIndex(-1)
        self.pdf.close()
        self.viewer.set_vector_source(self.editor.path, self.pdf.password())
        # Load from memory so PDFium's render workers never hold Windows locks
        # on revisions that Undo branching or closing needs to remove.
        self._buffer.close()
        self.pdf.load(self.editor.path)
        # Most local files load synchronously; statusChanged also covers asynchronous load.
        if self.pdf.status() == QPdfDocument.Status.Ready and self._initializing:
            self._populate_pages(target_page)
        elif self.pdf.status() == QPdfDocument.Status.Error:
            self._initializing = False
            raise PDFOperationError(tr("Il motore QtPdf non riesce ad aprire il file."))

    def _on_pdf_status(self, status) -> None:
        if status == QPdfDocument.Status.Ready and self._initializing:
            self._populate_pages(0 if self._pending_page is None else self._pending_page)

    def _populate_pages(self, target_page: int) -> None:
        self._initializing = False
        self._pending_page = None
        self.thumbs.reset_pages()
        if self.pdf.pageCount():
            self.jump_to_page(min(target_page, self.pdf.pageCount() - 1))
        self.search_model.setSearchString(self._query)
        self._schedule_thumbnails()
        self.changed.emit()

    def _schedule_thumbnails(self):
        self.thumbs.schedule()

    def _bookmark_clicked(self, index) -> None:
        page = index.data(int(QPdfBookmarkModel.Role.Page))
        if isinstance(page, int):
            location = index.data(int(QPdfBookmarkModel.Role.Location))
            self.viewer.pageNavigator().jump(page, location if isinstance(location, QPointF) else QPointF(), self.viewer.zoomFactor())

    def _on_page_changed(self, page: int) -> None:
        self.thumbs.select_page(page)
        self.page_changed.emit(page, self.pdf.pageCount())

    def jump_to_page(self, page: int) -> None:
        if page is None or not 0 <= page < self.pdf.pageCount():
            return
        self.viewer.pageNavigator().jump(page, QPointF(0, 0), self.viewer.zoomFactor())
        self._on_page_changed(page)

    def zoom_in(self) -> None:
        self.viewer.zoom_to(self.effective_zoom() * 1.2)
        self.changed.emit()

    def zoom_out(self) -> None:
        self.viewer.zoom_to(self.effective_zoom() / 1.2)
        self.changed.emit()

    def fit_width(self) -> None:
        self.viewer.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.changed.emit()

    def fit_page(self) -> None:
        self.viewer.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.changed.emit()

    def set_search(self, query: str, *, activate=True) -> None:
        self._query = query.strip()
        self._selected_search = -1
        self._auto_select = activate
        self.viewer.search_scroll.stop()
        self.viewer.setCurrentSearchResultIndex(-1)
        self.search_model.anchor = self.page
        self.search_model.setSearchString(self._query)

    def _on_search_updated(self, *_args) -> None:
        count = self.search_model.count()
        if self._auto_select and count and self._selected_search < 0:
            self.select_result(0)
            return
        self.search_changed.emit(self._selected_search + 1, count)
        self.viewer.viewport().update()

    def next_result(self, direction: int) -> None:
        count = self.search_model.count()
        if not count:
            self._on_search_updated()
            return
        index = (self._selected_search + direction) % count if self._selected_search >= 0 else (0 if direction > 0 else count - 1)
        self.select_result(index)

    def select_result(self, index: int) -> None:
        if not 0 <= index < self.search_model.count():
            return
        self._selected_search = index
        link = self.search_model.resultAtIndex(index)
        self.viewer.search_scroll.stop()
        vertical = self.viewer.verticalScrollBar()
        start = vertical.value()
        if link.page() != self.page:
            self.jump_to_page(link.page())
        # Bring the matching line into view without changing the user's zoom.
        bounds = link.rectangles()
        if bounds:
            rect = self.viewer.page_transform(link.page()).mapRect(bounds[0])
            if rect.top() < 0 or rect.bottom() > self.viewer.viewport().height():
                bar = self.viewer.verticalScrollBar()
                bar.setValue(bar.value() + int(rect.top() - self.viewer.viewport().height() / 3))
            if rect.left() < 0 or rect.right() > self.viewer.viewport().width():
                bar = self.viewer.horizontalScrollBar()
                bar.setValue(bar.value() + int(rect.left() - self.viewer.viewport().width() / 5))
        # Animate short jumps only. Large jumps should not queue intermediate page renders.
        end = vertical.value()
        if 0 < abs(start-end) <= self.viewer.viewport().height()*1.5:
            self.viewer.search_scroll.setStartValue(start)
            self.viewer.search_scroll.setEndValue(end)
            self.viewer.search_scroll.start()
        self.viewer.setCurrentSearchResultIndex(index)
        self.results.setCurrentIndex(self.search_model.index(index, 0))
        self._on_search_updated()

    def effective_zoom(self) -> float:
        return self.viewer.effective_zoom()

    def set_zoom(self, percent: int) -> None:
        self.viewer.zoom_to(percent / 100)
        self.changed.emit()

    def apply_edit(self, method: str, *args) -> None:
        if method != "fill_form" and not self.finish_form():
            raise PDFOperationError(tr("Correggi il campo del modulo oppure premi Esc per annullarlo."))
        scroll = (self.viewer.horizontalScrollBar().value(), self.viewer.verticalScrollBar().value())
        current = self.page
        getattr(self.editor, method)(*args)
        if method == "delete" and current >= self.count - 1:
            current = max(0, current - 1)
        elif method == "move":
            current += args[1]
        elif method == "insert_blank":
            current = args[0]
        self._pending_page = current
        self._reload(current)
        if method in ("fill_form", "replace_text", "replace_paragraph", "update_ink", "insert_signature", "move_note", "add_measurements"):
            self.viewer.horizontalScrollBar().setValue(scroll[0])
            self.viewer.verticalScrollBar().setValue(scroll[1])
        self.changed.emit()

    def undo(self) -> None:
        if self.signature.dirty:
            self.signature.cancel()
            return
        if self.ink.undo():
            return
        if not self.finish_form(self.undo):
            return
        if self.editor.undo():
            self._pending_page = self.page
            self._reload(self.page)

    def redo(self) -> None:
        if self.ink.redo():
            return
        if not self.finish_form(self.redo):
            return
        if self.editor.redo():
            self._pending_page = self.page
            self._reload(self.page)

    def show_signatures(self):
        if self.editor.document_info.signatures:
            dialog = SignatureSummaryDialog(self.editor, self)
            dialog.exec()
            dialog.deleteLater()

    def show_properties(self):
        if not self.finish_form(self.show_properties):
            return
        try:
            dialog = PropertiesDialog(self.editor, lambda values: self.apply_edit("update_metadata", values), self)
        except PDFOperationError as exc:
            self.message.emit(str(exc))
            return
        dialog.exec()
        dialog.deleteLater()

    def close_document(self, *, defer_cleanup=False) -> None:
        self.measurements.deactivate()
        self.signature.shutdown()
        self.ink.shutdown()
        self.inline_text.shutdown()
        self.form_designer.shutdown()
        self.inline_form.shutdown()
        self.thumbs.shutdown()
        self.viewer.set_vector_source(None)
        self.viewer.setSearchModel(None)
        self.viewer.setDocument(None)
        self.viewer.search_scroll.stop()
        self.search_model.discard_ocr()
        self.search_model.setDocument(None)
        self.bookmark_model.setDocument(None)
        self.pdf.close()
        self._buffer.close()
        self.editor.close(defer_cleanup=defer_cleanup)
