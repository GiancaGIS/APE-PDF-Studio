"""Direct text editing on the viewport; all PDF reads remain sandboxed RPCs."""
from collections import OrderedDict
from threading import Event

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QShortcut, QTextCursor, QTextDocument, QTextOption, QWheelEvent
from PySide6.QtWidgets import (
    QApplication, QColorDialog, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit,
    QMenu, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from ...core.localization import tr
from ...core.editing.paragraph_edit import ParagraphTarget, _plain
from ..dialogs.content_dialogs import _TextSignals, _TextTask, plain_label
from ..theme import theme_color
from ..icons import icon
from .text_carets import CaretMap


def tool(label, glyph, parent, *, checkable=False):
    button = QToolButton(parent)
    button.setText(label)
    button.setProperty("glyph", glyph)
    button.setIcon(icon(glyph))
    button.setAccessibleName(label)
    button.setToolTip(label)
    button.setCheckable(checkable)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


class ParagraphEdit(QPlainTextEdit):
    """Plain text only: PDF strings can never become HTML or external resources."""
    def text(self):
        # Qt's toPlainText converts nonbreaking spaces to ordinary spaces.
        return self.document().toRawText().replace('\u2029', '\n')

    def setText(self, text):
        self.setPlainText(text)


class InlineText(QObject):
    changed = Signal()

    def __init__(self, tab):
        super().__init__(tab.viewer)
        self.tab, self.view = tab, tab.viewer
        self.active = False
        self.control = None
        self.target = None
        self._epoch = 0
        self._closed = False
        self._finishing = False
        self._after_commit = None
        self._loading = False
        self._font_running = False
        self._preview_cancel = Event()
        self._font_cache = OrderedDict()
        self._preview_bbox = None
        self._preview_image = None
        self._color = None
        self._format_cursor = None
        self.boxes = OrderedDict()
        self._box_pending = set()
        self._signals = _TextSignals(self)
        self._signals.completed.connect(self._completed)
        self._font_timer = QTimer(self)
        self._font_timer.setSingleShot(True)
        self._font_timer.timeout.connect(self._font_info)

        self._return_to_line = None
        self._switching = False
        self._drag_anchor = None
        self._pending_selection = None
        self._composing = False
        self._caret_map = None
        self._comparing = False
        self._bar_shape = None
        self._bar_below = False
        self.hover = None
        self.bar = QFrame(self.view.viewport())
        self.bar.setObjectName("InlineTextToolbar")
        self.bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self.bar)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(5)
        row = QHBoxLayout()
        row.setSpacing(4)
        layout.addLayout(row)
        self.reflow = tool(tr("Correzione"), "edit_text", self.bar, checkable=True)
        self.reflow.toggled.connect(self._mode_changed)
        row.addWidget(self.reflow)
        self.new_button = tool(tr("Nuovo testo"), "new_text", self.bar, checkable=True)
        self.new_button.toggled.connect(self._new_block_toggled)
        row.addWidget(self.new_button)
        self.hint = plain_label(tr("Fai clic sul testo"), "Caption")
        self.hint.setWordWrap(False)
        row.addWidget(self.hint)
        self.size = QDoubleSpinBox()
        self.size.setRange(.5, 300)
        self.size.setDecimals(2)
        self.size.setSingleStep(.5)
        self.size.setSuffix(" pt")
        self.size.setFixedWidth(96)
        self.size.setAccessibleName(tr("Dimensione"))
        self.size.valueChanged.connect(self._style_changed)
        self.size.installEventFilter(self)
        row.addWidget(self.size)
        self.panel_size = QDoubleSpinBox()
        self.panel_size.setRange(.5, 300)
        self.panel_size.setDecimals(2)
        self.panel_size.setSingleStep(.5)
        self.panel_size.setSuffix(" pt")
        self.panel_size.setAccessibleName(tr("Dimensione"))
        self.panel_size.valueChanged.connect(self.size.setValue)
        self.size.valueChanged.connect(self.panel_size.setValue)
        self.bold = tool(tr("Grassetto"), "bold_text", self.bar, checkable=True)
        self.italic = tool(tr("Corsivo"), "italic_text", self.bar, checkable=True)
        for button in (self.bold, self.italic):
            button.clicked.connect(self._quick_style)
            row.addWidget(button)
        self.format_button = tool(tr("Formato testo"), "filters", self.bar, checkable=True)
        self.format_button.toggled.connect(self._format_toggled)
        row.addWidget(self.format_button)
        self.compare = tool(tr("Tieni premuto per vedere l’originale"), "original", self.bar)
        self.compare.pressed.connect(lambda: self._compare(True))
        self.compare.released.connect(lambda: self._compare(False))
        row.addWidget(self.compare)
        self.more = tool(tr("Altre opzioni"), "more", self.bar)
        menu = QMenu(self.more)
        self.more.setMenu(menu)
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.insert_action = menu.addAction(icon('new_text'), tr("Nuovo testo"), self.new_button.click)
        self.delete_button = menu.addAction(icon('delete'), tr("Elimina blocco"), self.delete_text)
        menu.addSeparator()
        self.done_button = menu.addAction(icon('exit'), tr("Esci da modifica"), self.request_exit)
        for action, glyph in ((self.insert_action, 'new_text'), (self.delete_button, 'delete'), (self.done_button, 'exit')):
            action.setProperty("glyph", glyph)
        row.addWidget(self.more)
        row.addStretch()
        self.cancel_button = tool(tr("Annulla"), "close", self.bar)
        self.cancel_button.clicked.connect(self.cancel)
        row.addWidget(self.cancel_button)
        self.apply = tool(tr("Applica"), "confirm", self.bar)
        self.apply.setObjectName("Primary")
        self.apply.setIcon(icon("confirm", theme_color("on_accent")))
        self.apply.setToolTip(tr("Applica") + " (Ctrl+Enter)")
        self.apply.clicked.connect(self.finish)
        row.addWidget(self.apply)
        self.exit_panel = QWidget()
        actions = QHBoxLayout(self.exit_panel)
        actions.setContentsMargins(0, 0, 0, 0)
        for title, slot in ((tr("Applica"), self.deactivate), (tr("Scarta"), self._discard_exit),
                            (tr("Continua"), self._continue)):
            button = QPushButton(title)
            button.clicked.connect(slot)
            actions.addWidget(button)
        layout.addWidget(self.exit_panel)
        self.exit_panel.hide()

        self.format_panel = QScrollArea(self.bar)
        self.format_panel.setFrameShape(QFrame.Shape.NoFrame)
        self.format_panel.setWidgetResizable(True)
        self.format_panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        form = QWidget()
        self.format_panel.setWidget(form)
        self.grid = QGridLayout(form)
        self.grid.setContentsMargins(2, 2, 2, 2)
        self.scope = plain_label("", "Scope")
        self.font_label = plain_label("", "Caption")
        self.family = QComboBox()
        self.family.setAccessibleName(tr("Famiglia del font"))
        for label, value in (("Font originale", None), ("Sans serif", 'helv'), ("Serif", 'tiro'), ("Monospazio", 'cour')):
            self.family.addItem(tr(label), value)
        self.family.currentIndexChanged.connect(self._style_changed)
        self.font_style = QComboBox()
        self.font_style.setAccessibleName(tr("Stile del testo"))
        for label in ("Stile originale", "Normale", "Grassetto", "Corsivo", "Grassetto corsivo"):
            self.font_style.addItem(tr(label))
        self.font_style.currentIndexChanged.connect(self._style_changed)
        self.color_button = QPushButton(tr("Colore testo"))
        self.color_button.clicked.connect(self._choose_color)
        self.alignment = QComboBox()
        self.alignment.addItems([tr("Sinistra"), tr("Centro"), tr("Destra"), tr("Giustificato")])
        self.alignment.setAccessibleName(tr("Allineamento"))
        self.alignment.currentIndexChanged.connect(self._value_changed)
        self.width = QDoubleSpinBox()
        self.width.setDecimals(2)
        self.width.setMinimum(1)
        self.width.setSuffix(' pt')
        self.width.setAccessibleName(tr("Larghezza del paragrafo"))
        self.width.setToolTip(tr("Larghezza del paragrafo"))
        self.width.valueChanged.connect(self._value_changed)
        for spin in (self.width, self.size, self.panel_size):
            spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reset_format = QPushButton(tr("Ripristina formato"))
        self.reset_format.clicked.connect(self._reset_format)
        self._initial_width = 0
        self._grid_shape = None
        layout.addWidget(self.format_panel)
        self.format_panel.hide()
        self.notice = plain_label("", "Caption")
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.notice)
        self.notice.hide()
        self.feedback = plain_label("", "EditFeedback")
        self.feedback.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.feedback.hide()
        layout.addWidget(self.feedback)
        self.try_reflow = QPushButton(tr("Prova riflusso"))
        self.try_reflow.clicked.connect(self.reflow.click)
        layout.addWidget(self.try_reflow)
        self.try_reflow.hide()
        self.bar.hide()
        self.view.viewport().installEventFilter(self)
        self.view.horizontalScrollBar().valueChanged.connect(self.reposition)
        self.view.verticalScrollBar().valueChanged.connect(self.reposition)
        self.view.zoomFactorChanged.connect(self.reposition)
        self.view.zoomModeChanged.connect(self.reposition)
        self.view.pageNavigator().currentPageChanged.connect(self._page_changed)
        self._box_shortcuts = []
        for key, step in (("Alt+Down", 1), ("Alt+Up", -1)):
            shortcut = QShortcut(QKeySequence(key), self.view)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setEnabled(False)
            shortcut.activated.connect(lambda step=step: self._step_box(step))
            self._box_shortcuts.append(shortcut)

    @property
    def dirty(self):
        return self.control is not None and self.target is not None and (
            self.control.text() != self.target.text or self.size.value() != self._initial_size
            or (isinstance(self.target, ParagraphTarget) and self.alignment.currentIndex() != self.target.alignment)
            or self._formatting() is not None)

    @property
    def committing(self):
        return self._finishing

    def _mode_changed(self, checked):
        if self.control is not None and not self._finishing:
            if checked and not isinstance(self.target, ParagraphTarget):
                with QSignalBlocker(self.reflow):
                    self.reflow.setChecked(False)
                self._expand_to_paragraph()
                return
            if not checked and self._return_to_line:
                target, draft, expanded = self._return_to_line
                if (self.control.text() == expanded and self._formatting() is None
                        and self.alignment.currentIndex() == self.target.alignment
                        and self.size.value() == self._initial_size):
                    self._switch_target(target, draft, False)
                    return
        if not self.finish(lambda: self.reflow.setChecked(checked)):
            with QSignalBlocker(self.reflow):
                self.reflow.setChecked(not checked)
            return
        self.boxes.clear()
        self._mode_label()
        if self.active:
            self._idle()
            self._page_changed()
            self.reposition()
            self.view.viewport().update()

    def _mode_label(self):
        paragraph = self.reflow.isChecked() or isinstance(self.target, ParagraphTarget)
        label = tr("Paragrafo") if paragraph else tr("Correzione")
        self.reflow.setText(label)
        self.reflow.setAccessibleName(label)
        glyph = "paragraph" if paragraph else "edit_text"
        self.reflow.setProperty("glyph", glyph)
        self.reflow.setIcon(icon(glyph))
        self.reflow.setEnabled(not isinstance(self.target, ParagraphTarget) or bool(self.target.members))
        self.reflow.setToolTip(tr("Passa a Correzione") if paragraph else tr("Prova riflusso"))

    def _expand_to_paragraph(self):
        if self._switching:
            return
        if self._formatting() is not None or self.size.value() != self._initial_size:
            self.feedback.setText(tr("Applica o ripristina il formato prima di cambiare modalità."))
            self.feedback.show()
            self.reposition()
            return
        self._switching = True
        editor, (page, point) = self.tab.editor, self._cursor_position
        position = point.x(), point.y()
        self._task("expand", (self._epoch, editor.path), lambda: editor.paragraph_at(page, position))

    def _switch_target(self, target, draft, paragraph, previous=None):
        self.cancel()
        self.boxes.clear()
        with QSignalBlocker(self.reflow):
            self.reflow.setChecked(paragraph)
        self._return_to_line = previous
        self._completed("target", (self._epoch, self.tab.editor.path), target, None)
        self.control.setText(draft)
        if paragraph:
            cursor = self.control.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.control.setTextCursor(cursor)
        self._page_changed()

    def activate(self):
        if self._closed or not self.view.editable or self.tab.form_designer.isVisible():
            return False
        if not self.tab.signature.finish():
            return False
        if not self.tab.inline_form.finish():
            return False
        if self.tab.ink.active and not self.tab.ink.deactivate():
            return False
        self.tab.measurements.deactivate()
        self.active = True
        for shortcut in self._box_shortcuts:
            shortcut.setEnabled(True)
        self.view._cancel_placement()
        self.view.clear_selection()
        self.feedback.clear()
        self.feedback.hide()
        self.bar.show()
        self._idle()
        self._page_changed()
        self.reposition()
        self.view.setFocus()
        self.changed.emit()
        return True

    def toggle(self):
        result = self.request_exit() if self.active else self.activate()
        # A failed validation must restore the checkable toolbar action too.
        self.changed.emit()
        return result

    def request_exit(self):
        if self.dirty and not self._finishing:
            self.exit_panel.show()
            self.feedback.setText(tr("Vuoi applicare la modifica prima di uscire?"))
            self.feedback.show()
            self.reposition()
            return False
        return self.deactivate()

    def _discard_exit(self):
        self.cancel()
        self.deactivate()

    def _continue(self):
        self.exit_panel.hide()
        self.feedback.hide()
        self.reposition()
        if self.control:
            self.control.setFocus()

    def deactivate(self):
        if not self.finish(self.deactivate):
            return False
        self.active = False
        for shortcut in self._box_shortcuts:
            shortcut.setEnabled(False)
        with QSignalBlocker(self.new_button):
            self.new_button.setChecked(False)
        self.boxes.clear()
        self.bar.hide()
        self.view.viewport().update()
        self.changed.emit()
        return True

    def _idle(self):
        self._mode_label()
        self.hint.setText(tr("Fai clic in uno spazio libero della pagina per inserire il testo.")
                          if self.new_button.isChecked() else tr("Fai clic sul testo"))
        self.size.setEnabled(False)
        self.alignment.setEnabled(False)
        self.apply.setEnabled(False)
        self.delete_button.setEnabled(False)
        self.format_button.setEnabled(False)
        with QSignalBlocker(self.format_button):
            self.format_button.setChecked(False)
        self.format_panel.hide()
        self.reposition()

    def _new_block_toggled(self, checked):
        if not self.finish(lambda: self.new_button.setChecked(checked)):
            with QSignalBlocker(self.new_button):
                self.new_button.setChecked(not checked)
        if self.target is None:
            self._idle()
        self.reposition()

    def _format_toggled(self, checked):
        self._scope_label()
        self.format_panel.setVisible(checked)
        self.reposition()

    def _choose_color(self):
        if self.target is None or self._finishing:
            return
        current = self.target.color if self._color is None else self._color
        color = QColorDialog.getColor(QColor.fromRgb(current), self.bar, tr("Colore testo"))
        if color.isValid():
            self._color = color.rgb() & 0xffffff
            self.color_button.setText(color.name())
            self._style_changed()

    def _reset_format(self):
        self._color = None
        self._format_cursor = None
        with QSignalBlocker(self.size), QSignalBlocker(self.panel_size):
            self.size.setValue(self._initial_size)
            self.panel_size.setValue(self._initial_size)
        for widget in (self.family, self.font_style, self.width):
            with QSignalBlocker(widget):
                if widget is self.width:
                    self.width.setValue(self._initial_width)
                else:
                    widget.setCurrentIndex(0)
        self.color_button.setText(tr("Colore testo"))
        if isinstance(self.target, ParagraphTarget):
            with QSignalBlocker(self.alignment):
                self.alignment.setCurrentIndex(self.target.alignment)
        self._sync_style()
        self._value_changed()

    def _quick_style(self):
        self.font_style.setCurrentIndex(1 + int(self.bold.isChecked()) + 2 * int(self.italic.isChecked()))

    def _sync_style(self):
        index = self.font_style.currentIndex()
        self.bold.setChecked(bool(self.target.flags & 16) if not index else index in (2, 4))
        self.italic.setChecked(bool(self.target.flags & 2) if not index else index in (3, 4))

    def _selection(self):
        if isinstance(self.control, ParagraphEdit):
            cursor = self.control.textCursor()
            return cursor.selectionStart(), cursor.selectionEnd()
        start = self.control.selectionStart()
        if start < 0:
            start = self.control.cursorPosition()
            return start, start
        return start, self.control.selectionEnd()

    def _scope_label(self):
        if self.control is None:
            return
        a, b = self._selection()
        self.scope.setText(tr("Selezione") if a != b else
                           tr("Paragrafo") if isinstance(self.control, ParagraphEdit) else tr("Intero riquadro"))
        self.size.setToolTip(tr("Dimensione") + " · " + self.scope.text())
        self.panel_size.setToolTip(self.size.toolTip())

    def _style_changed(self, *_):
        if self.control is None:
            return
        a, b = self._selection()
        self._format_cursor = None
        if a != b:
            if isinstance(self.control, ParagraphEdit):
                self._format_cursor = QTextCursor(self.control.textCursor())
            else:
                self._format_cursor = (a, b)
                self._format_text = self.control.text()
        self._sync_style()
        self._scope_label()
        self._value_changed()

    def _formatting(self):
        bold, italic = ((None, None), (False, False), (True, False), (False, True),
                        (True, True))[self.font_style.currentIndex()]
        width = self.width.value() if isinstance(self.target, ParagraphTarget) and self.width.value() != self._initial_width else None
        formatting = self.family.currentData(), self._color, bold, italic, width
        if self._format_cursor is not None and (any(value is not None for value in formatting[:4])
                or self.size.value() != self._initial_size):
            data = self.control.text().encode('utf-16-le', errors='surrogatepass')
            offsets = (self._format_cursor if isinstance(self._format_cursor, tuple) else
                       (self._format_cursor.selectionStart(), self._format_cursor.selectionEnd()))
            selection = tuple(len(data[:2 * i].decode('utf-16-le', errors='ignore')) for i in offsets)
            return (*formatting, selection)
        return formatting if any(value is not None for value in formatting) else None

    def _task(self, kind, key, operation, priority=1):
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().start(_TextTask(kind, key, operation, self._signals), priority)

    def _page_changed(self, *_):
        if not self.active or self._closed or self._finishing:
            return
        page = self.view.pageNavigator().currentPage()
        revision = self.tab.editor.path
        key = (revision, page, self.reflow.isChecked())
        # Keep only one page scan in flight while the user scrolls quickly.
        if page not in self.boxes and not self._box_pending:
            self._box_pending.add(key)
            editor = self.tab.editor
            resolver = editor.paragraph_boxes if self.reflow.isChecked() else editor.text_boxes
            self._task("boxes", key, lambda: resolver(page))

    def _step_box(self, step):
        page = self.tab.page
        boxes = self.boxes.get(page)
        if not boxes or self._finishing:
            return
        current = self.target.display_bbox if self.target is not None and self.target.page == page else None
        index = boxes.index(current) if current in boxes else (-1 if step > 0 else 0)
        left, top, right, bottom = boxes[(index + step) % len(boxes)]
        with QSignalBlocker(self.new_button):
            self.new_button.setChecked(False)
        self.start(page, QPointF((left + right) / 2, (top + bottom) / 2))

    def start(self, page, point):
        if not self.finish(lambda: self.start(page, point)) or (not self.active and not self.activate()):
            return False
        self._loading = True
        self.feedback.clear()
        self.feedback.hide()
        self.hint.setText(tr("Lettura del testo in corso…"))
        editor = self.tab.editor
        key = (self._epoch, editor.path)
        position = (point.x(), point.y())
        self._cursor_position = page, QPointF(point)
        if self.new_button.isChecked():
            resolver = editor.new_paragraph_at
        else:
            resolver = editor.paragraph_at if self.reflow.isChecked() else editor.text_at
        self._task("target", key, lambda: resolver(page, position))
        self.reposition()
        return True

    def _completed(self, kind, key, value, error):
        if self._closed:
            return
        if kind == 'commit':
            if key[0] == self._epoch:
                self._commit_completed(error)
            return
        if kind == "boxes":
            self._box_pending.discard(key)
            if self.active and key[0] == self.tab.editor.path and key[2] == self.reflow.isChecked():
                self.boxes[key[1]] = value if not error else []
                while len(self.boxes) > 3:
                    self.boxes.popitem(last=False)
                self.view.viewport().update()
            self._page_changed()
            return
        if not self.active or key[0] != self._epoch or self._finishing:
            return
        if kind == "expand":
            self._switching = False
            if self.control is None or key[1] != self.tab.editor.path:
                return
            if (not error and self.target in value.members and self._formatting() is None
                    and self.size.value() == self._initial_size):
                offsets = []
                _plain(value.members, offsets)
                start = offsets[value.members.index(self.target)]
                draft = self.control.text()
                expanded = value.text[:start] + draft + value.text[start + len(self.target.text):]
                self._switch_target(value, expanded, True, (self.target, draft, expanded))
            else:
                self.feedback.setText(error or tr("Non è possibile estendere la selezione al paragrafo."))
                self.feedback.show()
                self.reposition()
            return
        if kind == "target":
            self._loading = False
            if key[1] != self.tab.editor.path:
                error = tr("Il documento è cambiato. Seleziona nuovamente il testo.")
            if error:
                self._idle()
                self.feedback.setText(error)
                self.feedback.show()
                self.reposition()
                return
            self.target = value
            self.hover = None
            self._mode_label()
            self._font_cache.clear()
            with QSignalBlocker(self.size):
                self.size.setValue(value.size)
            self._initial_size = self.size.value()
            self.size.setEnabled(True)
            paragraph = isinstance(value, ParagraphTarget)
            with QSignalBlocker(self.new_button):
                self.new_button.setChecked(False)
            with QSignalBlocker(self.width):
                self.width.setMaximum(value.column_limit if paragraph else 1)
                self.width.setValue(value.layout_bbox[2] - value.layout_bbox[0] if paragraph else 1)
            self._initial_width = self.width.value()
            self.width.setEnabled(paragraph)
            self._reset_format()
            with QSignalBlocker(self.alignment):
                self.alignment.setCurrentIndex(value.alignment if paragraph else 0)
            self.alignment.setEnabled(paragraph)
            self.apply.setEnabled(True)
            self.delete_button.setEnabled(bool(value.text))
            self.format_button.setEnabled(True)
            if paragraph:
                self.control = ParagraphEdit(self.view.viewport())
                self.control.setPlainText(value.text)
                self.control.setTabChangesFocus(True)
                self.control.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
                self.control.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
                self.control.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                self.control.document().setDocumentMargin(1)
                self.control.viewport().installEventFilter(self)
            else:
                self.control = QLineEdit(value.text, self.view.viewport())
                self.control.setMaxLength(8000)
            self.control.setAccessibleName(tr("Modifica testo sulla pagina"))
            self.control.setMinimumSize(0, 0)
            self.control.installEventFilter(self)
            self.control.textChanged.connect(self._value_changed)
            self.control.selectionChanged.connect(self._scope_label)
            self.control.cursorPositionChanged.connect(self._cursor_changed)
            self.control.selectionChanged.connect(self._cursor_changed)
            self._scope_label()
            self._set_original_map()
            self.view.edit_target = value.page, value.display_bbox
            self.reposition()
            self.control.show()
            self.control.raise_()
            self.control.setFocus(Qt.FocusReason.MouseFocusReason)
            page, point = self._cursor_position
            position = self.view.page_transform(page).map(point).toPoint()
            local = self.control.mapFrom(self.view.viewport(), position)
            if self._caret_map:
                self._set_cursor(self._caret_map.nearest(point))
                if self._pending_selection:
                    self._select_on_page(*self._pending_selection)
                    self._pending_selection = None
            elif paragraph:
                self.control.setTextCursor(self.control.cursorForPosition(self.control.viewport().mapFrom(self.control, local)))
            else:
                self.control.setCursorPosition(self.control.cursorPositionAt(local))
            self.font_label.setText(value.font if value.text else tr("Scrivi il testo nel nuovo riquadro."))
            return
        self._font_running = False
        if self.control is None or key[2] != self.tab.editor.path:
            return
        draft = key[1]
        if not error and value[0] is not None:
            self._font_cache[draft] = value
            while len(self._font_cache) > 4:
                self._font_cache.popitem(last=False)
        if draft == self._layout_key():
            if error:
                self.feedback.setText(error)
                self.feedback.show()
            elif value[0] is not None:
                self._show_layout(*value)
            elif not self._font_timer.isActive():
                self._font_info()
            self.reposition()
        elif not self._font_timer.isActive():
            self._font_info()

    def _layout_key(self):
        size = self.target.size if self.size.value() == self._initial_size else self.size.value()
        alignment = self.alignment.currentIndex() if isinstance(self.target, ParagraphTarget) else None
        return self.control.text(), size, alignment, self._formatting(), True

    def _show_layout(self, value, data):
        self._preview_bbox = value['bbox'] if value['fits'] else None
        fonts = ', '.join(dict.fromkeys(run[4] for run in value['runs'])) or value['font']
        self.font_label.setText(tr('Paragrafo: {0} righe · font: {1}', value['lines'], fonts)
                               if isinstance(self.target, ParagraphTarget) else tr("Font di scrittura: ") + fonts)
        if value['fallback']:
            self.font_label.setText(self.font_label.text() + tr(' · font compatibile'))
        if self.exit_panel.isHidden():
            self.feedback.setText(value['message'])
            self.feedback.setVisible(not value['fits'])
        self._preview_image = None
        if data is not None:
            bbox, width, height = value['raster']
            x0, y0, x1, y1 = bbox
            page_size = self.tab.pdf.pagePointSize(self.target.page)
            pad = max(1., (x1 - x0) / width, (y1 - y0) / height)
            if max(-x0, -y0, x1 - page_size.width(), y1 - page_size.height()) <= pad + .25:
                self._preview_image = (QRectF(x0, y0, x1 - x0, y1 - y0),
                                       QImage(data, width, height, width * 3, QImage.Format.Format_RGB888).copy())
                self._caret_map = CaretMap(self.control.text(), [(run[0], run[5], run[6]) for run in value['runs']])
        self.try_reflow.setVisible(not value['fits'] and not isinstance(self.target, ParagraphTarget))
        self.apply.setEnabled(value['fits'])
        if value['fits']:
            notes = [tr("Font sostitutivo · {0}", fonts[:80])] if value['fallback'] else []
            if value['message']:
                notes.append(value['message'])
            self.notice.setText('  ·  '.join(notes))
            self.notice.setVisible(bool(notes))
        self.compare.setEnabled(self._preview_image is not None)
        self.view.edit_target = self.target.page, self._preview_bbox or self.target.display_bbox
        self.reposition()
        self.view.viewport().update()

    def _font_info(self):
        if self.control is None or self._closed or self._finishing or not self.dirty:
            return
        draft = self._layout_key()
        if draft in self._font_cache:
            self._show_layout(*self._font_cache[draft])
            return
        if self._font_running:
            return
        self._font_running = True
        self.font_label.setText(tr("Analisi del font in corso…"))
        editor, target = self.tab.editor, self.target
        cancel = self._preview_cancel = Event()
        text, size, alignment, formatting, raster = draft
        self._task('layout', (self._epoch, draft, editor.path),
                   lambda: editor.preview_text(target, text, size, alignment, formatting,
                                               raster=raster, cancelled=cancel))

    def _cursor_changed(self, *_):
        self.view.viewport().update()

    def _set_original_map(self):
        members = self.target.members if isinstance(self.target, ParagraphTarget) else (self.target,)
        self._caret_map = CaretMap(self.target.text, [(m.text, m.display_bbox, m.stops) for m in members])

    def _set_cursor(self, position, anchor=None):
        if isinstance(self.control, ParagraphEdit):
            cursor = self.control.textCursor()
            cursor.setPosition(position if anchor is None else anchor)
            cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
            self.control.setTextCursor(cursor)
        elif anchor is None or anchor == position:
            self.control.setCursorPosition(position)
        else:
            self.control.setSelection(anchor, position - anchor)

    def _select_word(self, position):
        if isinstance(self.control, ParagraphEdit):
            cursor = self.control.textCursor()
            cursor.setPosition(position)
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            self.control.setTextCursor(cursor)
        else:
            document = QTextDocument()
            document.setPlainText(self.control.text())
            cursor = QTextCursor(document)
            cursor.setPosition(position)
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            self._set_cursor(cursor.selectionEnd(), cursor.selectionStart())

    def _select_on_page(self, point, word):
        if self._loading:
            self._pending_selection = point, word
        elif self._caret_map and self.control:
            index = self._caret_map.nearest(point)
            if word:
                self._select_word(index)
            else:
                self._set_cursor(index, self._caret_map.nearest(self._cursor_position[1]))

    def _mouse_edit(self, watched, event):
        if event.type() == QEvent.Type.MouseButtonRelease:
            self._drag_anchor = None
            return False
        if event.type() == QEvent.Type.MouseMove:
            if self._drag_anchor is None or not event.buttons() & Qt.MouseButton.LeftButton:
                return False
        elif event.button() != Qt.MouseButton.LeftButton:
            return False
        point = watched.mapTo(self.view.viewport(), event.position())
        inverse, ok = self.view.page_transform(self.target.page).inverted()
        if not ok:
            return False
        position = self._caret_map.nearest(inverse.map(point))
        if event.type() == QEvent.Type.MouseButtonDblClick:
            self._drag_anchor = None
            self._select_word(position)
        else:
            if event.type() == QEvent.Type.MouseButtonPress:
                self.control.setFocus(Qt.FocusReason.MouseFocusReason)
                self._drag_anchor = position
            self._set_cursor(position, self._drag_anchor)
        return True

    def _compare(self, active):
        self._comparing = active
        self.view.viewport().update()
        if not active and self.control:
            self.control.setFocus()

    def paint_preview(self, painter, page, transform):
        if self.target is None or self.target.page != page or self._composing or self._comparing:
            return
        if self._preview_image is not None:
            bounds, image = self._preview_image
            painter.drawImage(transform.mapRect(bounds), image)
        if self._caret_map and self.control:
            self._caret_map.paint(painter, transform, self._selection(), self.control.hasFocus(), theme_color('accent'))

    def _value_changed(self, *_):
        if self.control is not None:
            self._preview_cancel.set()
            self._preview_image = self._preview_bbox = self._caret_map = None
            self.view.edit_target = self.target.page, self.target.display_bbox
            self.view.viewport().update()
            self.exit_panel.hide()
            self.notice.hide()
            self.compare.setEnabled(False)
            self._comparing = False
            self.try_reflow.hide()
            self.apply.setEnabled(True)
            if isinstance(self._format_cursor, tuple):
                self._track_selection()
            if self.dirty:
                self._font_timer.start(110)
            else:
                self._set_original_map()
                self.font_label.setText(self.target.font)
            self.feedback.clear()
            self.feedback.hide()
            self.reposition()
            self.changed.emit()

    def finish(self, when_ready=None):
        if self._closed:
            return True
        if self._finishing:
            if callable(when_ready) and self._after_commit is None:
                self._after_commit = when_ready
            return False
        if not self.dirty:
            self.cancel()
            return True
        known = self._font_cache.get(self._layout_key())
        if known and not known[0]['fits']:
            self._show_layout(*known)
            self.control.setFocus()
            return False
        text, size, alignment, formatting, _ = self._layout_key()
        method = 'replace_text' if alignment is None else 'replace_paragraph'
        args = (self.target, text, size) + (() if alignment is None else (alignment,)) + (formatting,)
        self._commit(method, args, when_ready if callable(when_ready) else None)
        return False

    def delete_text(self):
        if self.target is not None and self.target.text and not self._finishing:
            self._commit('delete_text', (self.target,), None)

    def _commit(self, method, args, when_ready):
        self._epoch += 1
        self._preview_cancel.set()
        self._font_timer.stop()
        self._finishing = True
        self._after_commit = when_ready
        self.feedback.setText(tr("Applicazione della modifica in corso…"))
        self.feedback.show()
        self._enable_editing(False)
        self.reposition()
        editor = self.tab.editor
        self._task('commit', (self._epoch, editor.path), lambda: getattr(editor, method)(*args), priority=10)
        self.changed.emit()

    def _enable_editing(self, enabled):
        self.control.setReadOnly(not enabled)
        self.size.setEnabled(enabled)
        self.alignment.setEnabled(enabled and isinstance(self.target, ParagraphTarget))
        self.delete_button.setEnabled(enabled and bool(self.target.text))
        self.format_panel.setEnabled(enabled)
        for widget in (self.apply, self.new_button, self.format_button, self.more, self.exit_panel, self.bold,
                       self.italic, self.try_reflow,
                       self.reflow, self.cancel_button, self.done_button):
            widget.setEnabled(enabled)

    def _commit_completed(self, error):
        self._finishing = self._font_running = False
        when_ready, self._after_commit = self._after_commit, None
        self._enable_editing(True)
        if error:
            self.feedback.setText(error)
            self.feedback.show()
            self.reposition()
            self.control.setFocus()
            self.changed.emit()
            return
        page = self.target.page
        self.cancel()
        self.boxes.clear()
        self.tab.publish_text_revision(page)
        self._page_changed()
        self.view.setFocus()
        if when_ready is not None:
            when_ready()

    def cancel(self):
        if self._finishing:
            return
        self._epoch += 1
        self._preview_cancel.set()
        self._font_timer.stop()
        self._font_running = False
        self._loading = False
        control, self.control = self.control, None
        self.target = None
        self._format_cursor = None
        self._preview_bbox = None
        self._preview_image = None
        self._return_to_line = self._caret_map = self._drag_anchor = None
        self._pending_selection = None
        self._bar_below = False
        self._switching = self._composing = False
        self.hover = None
        self._comparing = False
        self.notice.hide()
        self.compare.setEnabled(False)
        self.try_reflow.hide()
        self.exit_panel.hide()
        self.view.edit_target = None
        if control is not None:
            control.hide()
            control.deleteLater()
        self.feedback.clear()
        self.feedback.hide()
        if self.active:
            self._idle()
        self.view.viewport().update()
        self.changed.emit()

    def document_changed(self):
        self.cancel()
        self.boxes.clear()
        self._page_changed()

    def shutdown(self):
        if self._closed:
            return
        self._closed = True
        self.active = False
        for shortcut in self._box_shortcuts:
            shortcut.setEnabled(False)
        self.cancel()
        self.boxes.clear()
        self.bar.hide()

    def _track_selection(self):
        old, text = self._format_text, self.control.text()
        if old == text:
            return
        self._format_text = text
        first = 0
        while first < min(len(old), len(text)) and old[first] == text[first]:
            first += 1
        tail = 0
        while tail < min(len(old), len(text)) - first and old[-1-tail] == text[-1-tail]:
            tail += 1
        start = len(old[:first].encode('utf-16-le', errors='surrogatepass')) // 2
        end = len(old[:len(old)-tail].encode('utf-16-le', errors='surrogatepass')) // 2
        delta = (len(text.encode('utf-16-le', errors='surrogatepass'))
                 - len(old.encode('utf-16-le', errors='surrogatepass'))) // 2
        a, b = self._format_cursor
        if end <= a:
            a, b = a + delta, b + delta
        elif start < b:
            a, b = min(a, start), max(end, b) + delta
        self._format_cursor = a, b
        if a >= b:
            self._reset_format()

    def _arrange_bar(self, width, height):
        editing = self.control is not None
        paragraph = isinstance(self.target, ParagraphTarget)
        key = width, editing, self.reflow.text(), self.hint.text(), self.bar.font().toString()
        if key != self._bar_shape:
            self._bar_shape = key
            self._arrange_row(width, editing)
        self._arrange_panel(width, height, paragraph)
        self.bar.setFixedWidth(width)
        self.bar.layout().activate()
        self.bar.setFixedHeight(self.bar.heightForWidth(width) if self.bar.hasHeightForWidth()
                                else self.bar.sizeHint().height())

    def _arrange_row(self, width, editing):
        self.compare.setVisible(editing)
        self.new_button.setVisible(not editing)
        self.insert_action.setVisible(editing)
        self.cancel_button.setVisible(editing)
        self.apply.setVisible(editing)
        self.format_button.setVisible(editing)
        self.hint.hide()
        for button in (self.reflow, self.format_button, self.apply, self.new_button):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        for widget in (self.size, self.bold, self.italic):
            widget.hide()
        # Prefer the mode name and the size control. Check actual translated
        # minimum sizes, including the current system font and display scale.
        row = self.bar.layout().itemAt(0).layout()
        def fits():
            row.invalidate()
            return row.minimumSize().width() + 20 <= width
        for button in (self.reflow, self.new_button, self.apply, self.format_button):
            if not button.isHidden():
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                if not fits():
                    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        if editing:
            self.size.show()
            if not fits():
                self.size.hide()
            self.bold.show()
            self.italic.show()
            if not fits():
                self.bold.hide()
                self.italic.hide()
        else:
            self.hint.show()
            if not fits():
                self.hint.hide()

    def _arrange_panel(self, width, height, paragraph):
        if not self.format_panel.isHidden():
            fields = [self.family, self.font_style, self.color_button, self.reset_format]
            if self.size.isHidden():
                fields.insert(0, self.panel_size)
            if paragraph:
                fields.extend((self.alignment, self.width))
            columns = min(3 if len(fields) >= 6 else 2,
                          max(1, (width - 44) // (max(w.minimumSizeHint().width() for w in fields) + 10)))
            shape = columns, tuple(fields)
            if self._grid_shape != shape:
                self._grid_shape = shape
                while self.grid.count():
                    self.grid.takeAt(0).widget().hide()
                self.grid.addWidget(self.scope, 0, 0, 1, columns)
                self.scope.show()
                for i, widget in enumerate(fields):
                    self.grid.addWidget(widget, 1 + i // columns, i % columns)
                    widget.show()
                self.grid.addWidget(self.font_label, 2 + i // columns, 0, 1, columns)
                self.font_label.show()
            self.format_panel.setFixedHeight(max(50, min(height // 2, self.grid.sizeHint().height() + 8)))

    def reposition(self, *_):
        if not self.active:
            return
        viewport = self.view.viewport()
        width = min(610, max(140, viewport.width() - 20))
        self._arrange_bar(width, viewport.height())
        bar_x = max(0, (viewport.width() - width) // 2)
        bar_y = 10
        if self.control is not None and self.target is not None:
            paragraph = isinstance(self.target, ParagraphTarget)
            if self.target.page not in self.view.page_rects():
                self.control.hide()
                return
            left, top, right, bottom = self._preview_bbox or self.target.display_bbox
            transform = self.view.page_transform(self.target.page)
            rect = transform.mapRect(QRectF(left, top, right - left, bottom - top)).adjusted(-3, -2, 3, 2)
            height = max(48 if paragraph else 24, round(rect.height()))
            self.control.setGeometry(round(rect.left()), round(rect.top()), max(24, round(rect.width())), height)
            font = QFont(self.target.font.split('+')[-1])
            formatting = self._formatting() if self._format_cursor is None else None
            bold, italic = formatting[2:4] if formatting is not None else (None, None)
            bold = bool(self.target.flags & 16) if bold is None else bold
            italic = bool(self.target.flags & 2) if italic is None else italic
            font.setBold(bold)
            font.setItalic(italic)
            points = self._initial_size if self._format_cursor is not None else self.size.value()
            pixels = max(6, min(240, round(points * abs(transform.m11()))))
            font.setPixelSize(pixels)
            self.control.setFont(font)
            name = self.target.font.lower()
            family = ('Courier New' if any(part in name for part in ('cour', 'mono')) else
                      'Times New Roman' if any(part in name for part in ('times', 'roman')) else
                      'Arial' if any(part in name for part in ('helv', 'arial', 'sans')) else 'Segoe UI')
            if formatting is not None:
                family = {'helv': 'Arial', 'tiro': 'Times New Roman', 'cour': 'Courier New'}.get(formatting[0], family)
            color = self.target.color if self._color is None or self._format_cursor is not None else self._color
            live = bool(self._caret_map) and not self._composing
            background = "transparent" if live else ("#252525" if QColor.fromRgb(color).lightness() > 166 else "#ffffff")
            border = "transparent" if live else theme_color("accent")
            css = (f"QLineEdit, QPlainTextEdit {{ color: #{color:06x}; background: {background}; "
                   f"border: 2px solid {border}; border-radius: 1px; "
                   f"font-size: {pixels}px; font-family: '{family}'; "
                   f"font-weight: {'bold' if bold else 'normal'}; font-style: {'italic' if italic else 'normal'}; "
                   "padding: 0px; margin: 0px; min-height: 0px; }")
            if self.control.styleSheet() != css:
                self.control.setStyleSheet(css)
            self.control.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
            if paragraph:
                self.control.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if live
                                                        else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self.control.viewport().setAutoFillBackground(not live)
                self.control.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
            if paragraph and not live:
                last = self.control.document().lastBlock()
                content_height = self.control.blockBoundingGeometry(last).bottom() + 8
                available = self.target.display_layout_bbox
                limit = transform.mapRect(QRectF(available[0], available[1], available[2]-available[0], available[3]-available[1])).height()
                self.control.resize(self.control.width(), max(height, min(round(limit), round(content_height))))
            self.control.setVisible(rect.intersects(QRectF(viewport.rect())))
            lower = max(10, viewport.height() - self.bar.height() - 10)
            if rect.intersects(QRectF(bar_x, 10, width, self.bar.height())):
                self._bar_below = True
            elif rect.intersects(QRectF(bar_x, lower, width, self.bar.height())):
                self._bar_below = False
            if self._bar_below:
                bar_y = lower
        self.bar.move(bar_x, bar_y)
        self.bar.raise_()

    def eventFilter(self, watched, event):
        if self._closed:
            return False
        if watched is self.view.viewport():
            if event.type() == QEvent.Type.Resize:
                QTimer.singleShot(0, self.reposition)
            if self.active and event.type() == QEvent.Type.Leave:
                self.hover = None
                self.view.viewport().update()
            if self.active and (event.type() == QEvent.Type.MouseButtonDblClick
                                and event.button() == Qt.MouseButton.LeftButton
                                or event.type() == QEvent.Type.MouseMove and event.buttons() & Qt.MouseButton.LeftButton):
                hit = self.view.point_on_page(event.position())
                word = event.type() == QEvent.Type.MouseButtonDblClick
                if hit and word and self.control is None and not self._loading:
                    self.start(*hit)
                if hit and (self._loading or self.control) and self._cursor_position[0] == hit[0]:
                    self._select_on_page(hit[1], word)
                return True
            return False
        text_viewport = self.control.viewport() if isinstance(self.control, QPlainTextEdit) else None
        if self.control and watched is self.control and event.type() == QEvent.Type.InputMethod:
            self._composing = bool(event.preeditString())
            self.reposition()
            self.view.viewport().update()
        if (self.control and watched is (text_viewport or self.control)
                and self._caret_map and not self._composing):
            if event.type() == QEvent.Type.Paint:
                return True
            if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
                                QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
                return self._mouse_edit(watched, event)
        if watched in (self.control, self.size, text_viewport):
            if event.type() == QEvent.Type.ShortcutOverride and event.key() in (
                    Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                event.accept()
                return True
            if event.type() == QEvent.Type.KeyPress:
                if event.key() == Qt.Key.Key_Escape:
                    self.cancel()
                    self.view.setFocus()
                    return True
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    if isinstance(self.control, QPlainTextEdit) and watched is not self.size and not event.modifiers() & (
                            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
                        return False
                    if self.finish():
                        self.view.setFocus()
                    return True
            if watched in (self.control, text_viewport) and event.type() == QEvent.Type.Wheel:
                if isinstance(self.control, QPlainTextEdit) and self.control.verticalScrollBar().isVisible() and not event.modifiers() & (
                        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
                    return False
                position = QPointF(self.view.viewport().mapFromGlobal(event.globalPosition().toPoint()))
                wheel = QWheelEvent(position, event.globalPosition(), event.pixelDelta(), event.angleDelta(),
                                    event.buttons(), event.modifiers(), event.phase(), event.inverted())
                QApplication.sendEvent(self.view.viewport(), wheel)
                event.accept()
                return True
        return False
