"""Visual page organization, numbering and outline management."""
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ...core.errors import PDFOperationError
from ...core.localization import tr
from .document_tools import EditProgress
from ..icons import icon
from ..theme import theme_color
from ..viewer.thumbnails import ThumbnailList


def execute(parent, editor, method, *args):
    progress = EditProgress(editor, method, args, parent)
    try:
        return progress.execute()
    finally:
        progress.deleteLater()


def buttons(layout, dialog):
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    layout.addWidget(box)
    return box


class PageGrid(ThumbnailList):
    dropped = Signal(int, str)
    target_changed = Signal()

    def __init__(self, document):
        super().__init__(document)
        self.setViewMode(self.ViewMode.IconMode)
        self.setResizeMode(self.ResizeMode.Adjust)
        self.setMovement(self.Movement.Static)
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)
        self.setGridSize(QSize(164, 186))
        self.setDragDropMode(self.DragDropMode.DropOnly)
        self.setAutoScroll(False)
        self.setMinimumSize(340, 220)
        self.marker = None
        self._press = None
        self._moving = False
        self._scroll = QTimer(self)
        self._scroll.setInterval(35)
        self._scroll.timeout.connect(self._scroll_step)

    def reset_pages(self):
        super().reset_pages()
        for i in range(self.count()):
            self.item(i).setToolTip(tr("Pagina {0}", i + 1))

    def visible_pages(self):
        viewport = self.viewport().rect()
        return (i for i in range(self.count()) if self.visualItemRect(self.item(i)).intersects(viewport))

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            point = event.position().toPoint()
            item = self.itemAt(point)
            if item and item.isSelected():
                self._press = point

    def mouseMoveEvent(self, event):
        if self._press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return super().mouseMoveEvent(event)
        point = event.position().toPoint()
        if not self._moving:
            if (point - self._press).manhattanLength() < QApplication.startDragDistance():
                return
            self._moving = True
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        self._track(point)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            moving = self._moving
            self._clear_drag()
            if moving:
                # The editor owns the order. Never let QListWidget move or
                # remove items itself, including on a multi-page selection.
                self.setState(self.State.NoState)
                self._drop_at(event.position().toPoint(), "")
                return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self._moving and event.key() == Qt.Key.Key_Escape:
            self._clear_drag()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event):
        self._clear_drag()
        super().hideEvent(event)

    def _clear_drag(self):
        self._press = None
        self._moving = False
        self._scroll.stop()
        self.viewport().unsetCursor()
        self._mark(None)

    def _track(self, point):
        self._point = point
        self._mark(self._target(point))
        if self.marker and (point.y() < 24 or point.y() >= self.viewport().height() - 24):
            if not self._scroll.isActive():
                self._scroll.start()
        else:
            self._scroll.stop()

    def _scroll_step(self):
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + (-20 if self._point.y() < 24 else 20))
        self._mark(self._target(self._point))

    def _target(self, point):
        if not self.count() or not self.viewport().rect().contains(point):
            return None
        item = self.itemAt(point)
        if item is None:
            # Hit the nearest cell even in the narrow gaps between thumbnails.
            # Empty space on the right belongs to the end of that row.
            cell = self.gridSize()
            first = self.visualItemRect(self.item(0)).center()
            row = (point.y() - first.y() + cell.height()//2) // cell.height()
            column = (point.x() - first.x() + cell.width()//2) // cell.width()
            for col in range(max(0, column), -1, -1):
                item = self.itemAt(first + QPoint(col * cell.width(), row * cell.height()))
                if item:
                    break
            if item is None:
                return self.count()-1, True
        return self.row(item), point.x() > self.visualItemRect(item).center().x()

    def _mark(self, target):
        if target != self.marker:
            self.marker = target
            self.viewport().update()
            self.target_changed.emit()

    def _drop_at(self, point, source):
        target = self._target(point)
        if target is not None:
            index, after = target
            self.dropped.emit(index + int(after), source)

    @staticmethod
    def _pdf(event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = urls[0].toLocalFile()
            if Path(path).suffix.lower() == ".pdf":
                return path
        return None

    def dragEnterEvent(self, event):
        if self._pdf(event) and event.possibleActions() & Qt.DropAction.CopyAction:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)
        if event.isAccepted():
            self._track(event.position().toPoint())

    def dragLeaveEvent(self, event):
        self._clear_drag()
        event.accept()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.marker is None:
            return
        index, after = self.marker
        rect = self.visualItemRect(self.item(index))
        x = rect.right()-2 if after else rect.left()+2
        painter = QPainter(self.viewport())
        painter.setPen(QPen(QColor(theme_color("accent")), 3))
        painter.drawLine(x, rect.top()+6, x, rect.bottom()-6)
        painter.end()

    def dropEvent(self, event):
        self._clear_drag()
        self.dragEnterEvent(event)
        if event.isAccepted():
            self._drop_at(event.position().toPoint(), self._pdf(event))


class Organizer(QDialog):
    def __init__(self, tab, window):
        super().__init__(window)
        self.tab, self.window = tab, window
        self.setWindowTitle(tr("Organizza pagine"))
        self.resize(930, 640)
        layout = QVBoxLayout(self)
        hint = QLabel(tr("Trascina sulla metà sinistra di una pagina per inserirla prima, sulla destra per inserirla dopo. Usa Ctrl o Maiusc per selezionare più pagine."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        for label, glyph, action in [(tr("Sinistra"), "rotate", "left"), (tr("Destra"), "rotate_right", "right"),
                (tr("Duplica"), "copy", "duplicate"), (tr("Elimina"), "delete", "delete"),
                (tr("Estrai"), "extract", "extract"), (tr("Inserisci PDF"), "insert", "insert")]:
            button = QPushButton(icon(glyph), label)
            button.clicked.connect(lambda checked=False, a=action: self.modify(a))
            tools.addWidget(button)
        tools.addStretch()
        self.status = QLabel()
        tools.addWidget(self.status)
        self.grid = PageGrid(tab.pdf)
        layout.addWidget(self.grid, 1)
        self.grid.dropped.connect(self.drop)
        self.grid.target_changed.connect(self.update_status)
        self.grid.itemSelectionChanged.connect(self.update_status)
        self.grid.itemDoubleClicked.connect(self.jump)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.targets = QComboBox()
        self.targets.setMinimumContentsLength(16)
        self.targets.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for i in range(window.tabs.count()):
            other = window.tabs.widget(i)
            if other is not tab and not other.editor.encrypted and not other.form_designer.isVisible():
                self.targets.addItem(other.title, other)
        if self.targets.count():
            row.addWidget(self.targets, 1)
            for label, move in [(tr("Copia in fondo"), False), (tr("Sposta in fondo"), True)]:
                button = QPushButton(label)
                button.clicked.connect(lambda checked=False, m=move: self.transfer(m))
                row.addWidget(button)
        row.addStretch()
        close = QPushButton(tr("Chiudi"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        self.refresh(tab.page)
        self.finished.connect(lambda _: self.grid.shutdown())

    def jump(self, item):
        self.tab.jump_to_page(self.grid.row(item))
        self.accept()

    def selected(self):
        return sorted(i.row() for i in self.grid.selectedIndexes())

    def update_status(self):
        if self.grid.marker is not None:
            page, after = self.grid.marker
            self.status.setText(tr("Dopo la pagina {0}", page + 1) if after else tr("Prima della pagina {0}", page + 1))
            return
        self.status.setText(tr("Selezione: {0} / {1}", len(self.selected()), self.tab.count))

    def refresh(self, page, selected=()):
        self.grid.reset_pages()
        self.grid.select_page(min(page, self.tab.count - 1))
        for index in selected:
            if 0 <= index < self.tab.count:
                self.grid.item(index).setSelected(True)
        self.update_status()

    def drop(self, position, source):
        self.modify("insert" if source else "move", position, source)

    def modify(self, action, position=None, source=None):
        tab = self.tab
        pages = self.selected()
        if not pages and action != "insert":
            return
        if position is None:
            position = pages[-1] + 1 if pages else tab.count
        if action == "delete" and QMessageBox.question(self, tr("Elimina"),
                tr("Eliminare le {0} pagine selezionate?", len(pages)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if action == "extract":
            proposed = self.window._choose_output_name(tab.editor.output_path, "_pages")
            file, _ = QFileDialog.getSaveFileName(self, tr("Salva pagine estratte"), proposed,
                tr("Documenti PDF (*.pdf)"), options=QFileDialog.Option.DontConfirmOverwrite)
            if file:
                path = self.window._pdf_output(file)
                if self.window._output_available(path, tab) and self.window._confirm_overwrite(path):
                    self.window._run(lambda: execute(self, tab.editor, "extract", pages, path), output=path)
            return
        if action == "insert":
            source = source or QFileDialog.getOpenFileName(self, tr("Inserisci PDF"), "", tr("Documenti PDF (*.pdf)"))[0]
            if not source:
                return
            method, args, page = "insert_pages", (source, None, position), position
        else:
            method, args = "organize_pages", (action, pages, position)
            page = position if action == "duplicate" else pages[0]
            if action == "move":
                page = position - sum(i < position for i in pages)
                if pages == list(range(page, page + len(pages))):
                    return
            if action == "delete":
                page = min(page, tab.count - len(pages) - 1)
        def apply():
            count = tab.count
            execute(self, tab.editor, method, *args, tab.editor.path)
            tab._reload(page)
            tab.changed.emit()
            if action in ("left", "right"):
                selected = pages
            elif action in ("move", "duplicate"):
                selected = range(page, page + len(pages))
            else:
                selected = range(page, page + tab.count - count)
            self.refresh(page, selected)
        self.window._run(apply)

    def transfer(self, move):
        dest, src = self.targets.currentData(), self.tab
        pages = self.selected()
        if not dest or not pages:
            return
        if move and len(pages) == src.count:
            QMessageBox.warning(self, tr("Organizza pagine"), tr("Non puoi eliminare l'ultima pagina."))
            return
        if not dest.finish_form(lambda: self.transfer(move) if self.isVisible() else None):
            return
        def apply():
            first = dest.count
            execute(self, dest.editor, "insert_pages", src.editor, pages, first, dest.editor.path)
            if move:
                try:
                    execute(self, src.editor, "organize_pages", "delete", pages, 0, src.editor.path)
                except PDFOperationError:
                    dest.editor.undo()
                    raise
                page = min(pages[0], src.count - len(pages) - 1)
                src._reload(page)
                src.changed.emit()
                self.refresh(page)
            dest._reload(first)
            dest.changed.emit()
        self.window._run(apply)


class NumberDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Numera pagine"))
        layout = QFormLayout(self)
        self.start = QSpinBox()
        self.start.setRange(0, 999999)
        self.start.setValue(1)
        self.position = QComboBox()
        self.position.addItems([tr("In basso a sinistra"), tr("In basso al centro"), tr("In basso a destra"),
                                tr("In alto a sinistra"), tr("In alto al centro"), tr("In alto a destra")])
        self.position.setCurrentIndex(1)
        self.font_size = QSpinBox()
        self.font_size.setRange(6, 48)
        self.font_size.setValue(11)
        self.font_size.setSuffix(" pt")
        self.total = QCheckBox(tr("Mostra anche il numero finale"))
        layout.addRow(tr("Primo numero"), self.start)
        layout.addRow(tr("Posizione"), self.position)
        layout.addRow(tr("Dimensione"), self.font_size)
        layout.addRow(self.total)
        buttons(layout, self)

    def arguments(self):
        return self.start.value(), self.position.currentIndex(), self.total.isChecked(), self.font_size.value()


class BookmarkDialog(QDialog):
    def __init__(self, tab, parent):
        super().__init__(parent)
        self.resize(570, 460)
        self.setWindowTitle(tr("Gestisci segnalibri"))
        layout = QVBoxLayout(self)
        hint = QLabel(tr("Trascina per riordinare o creare livelli. Le destinazioni saranno ricreate a inizio pagina, senza stili e zoom."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Titolo"), tr("Pagina")])
        self.tree.setColumnWidth(0, 380)
        self.tree.setDragDropMode(self.tree.DragDropMode.InternalMove)
        layout.addWidget(self.tree)
        def load(parent, model, depth=0):
            if depth > 64:
                raise PDFOperationError(tr("Segnalibri non validi."))
            for i in range(model.rowCount()):
                entry = model.child(i)
                page = entry.data(int(tab.bookmark_model.Role.Page))
                item = QTreeWidgetItem(parent, [entry.text(), str(page+1) if page is not None else "–"])
                if entry.rowCount():
                    load(item, entry, depth+1)
        load(self.tree, tab.bookmark_model.invisibleRootItem())
        self.tree.expandAll()
        form = QFormLayout()
        self.title = QLineEdit()
        self.title.setMaxLength(4096)
        self.page = QSpinBox()
        self.page.setRange(1, tab.count)
        self.page.setValue(tab.page+1)
        form.addRow(tr("Titolo"), self.title)
        form.addRow(tr("Pagina"), self.page)
        layout.addLayout(form)
        row = QHBoxLayout()
        layout.addLayout(row)
        for label, callback in [(tr("Aggiungi"), self.add), (tr("Sottolivello"), lambda: self.add(True)),
                                (tr("Elimina"), self.remove)]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            row.addWidget(button)
        self.tree.currentItemChanged.connect(self.select)
        self.title.textEdited.connect(self.edit)
        self.page.valueChanged.connect(self.edit)
        buttons(layout, self)

    def select(self, item, previous):
        if item:
            self.title.setText(item.text(0))
            self.page.blockSignals(True)
            self.page.setValue(int(item.text(1)) if item.text(1).isdigit() else 1)
            self.page.blockSignals(False)

    def edit(self, *args):
        item = self.tree.currentItem()
        if item:
            item.setText(0, self.title.text())
            item.setText(1, str(self.page.value()))

    def add(self, child=False):
        parent = self.tree.currentItem() if child else None
        title = self.title.text().strip() if not self.tree.currentItem() else ""
        item = QTreeWidgetItem(parent or self.tree, [title or tr("Nuovo segnalibro"), str(self.page.value())])
        if parent:
            parent.setExpanded(True)
        self.tree.setCurrentItem(item)
        self.title.setFocus()
        self.title.selectAll()

    def remove(self):
        item = self.tree.currentItem()
        if item:
            (item.parent() or self.tree.invisibleRootItem()).removeChild(item)

    def arguments(self):
        rows = []
        stack = [(self.tree.invisibleRootItem(), -1)]
        while stack:
            item, level = stack.pop()
            if level >= 0:
                rows.append((level, item.text(0), int(item.text(1))-1 if item.text(1).isdigit() else -1))
            stack.extend((item.child(i), level+1) for i in reversed(range(item.childCount())))
        return (rows,)

    def accept(self):
        if any(not title.strip() or page < 0 or level >= 64 for level, title, page in self.arguments()[0]):
            QMessageBox.warning(self, self.windowTitle(), tr("Segnalibri non validi."))
            return
        super().accept()
