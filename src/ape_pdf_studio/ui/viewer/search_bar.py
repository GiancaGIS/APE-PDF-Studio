"""Floating find controls, anchored to the active PDF pane."""
from PySide6.QtCore import QEvent, QPoint, QPropertyAnimation, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMenu, QMessageBox, QSizePolicy, QToolButton)

from ...core.editor import PDFOperationError, parse_page_range
from ...core.localization import tr
from ..icons import icon


class SearchBar(QFrame):
    def __init__(self, window):
        super().__init__(window)
        self.host = window
        self.setObjectName("SearchBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.hide()
        self.tab = None
        self.offset = self.drag = None
        self._watched = []
        self._position_timer = QTimer(self)
        self._position_timer.setSingleShot(True)
        self._position_timer.timeout.connect(self.reveal_match)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 6, 6)
        row.setSpacing(2)
        self.grip = QLabel()
        self.grip.setCursor(Qt.CursorShape.OpenHandCursor)
        self.grip.setToolTip(tr("Trascina per spostare la ricerca"))
        self.grip.installEventFilter(self)
        row.addWidget(self.grip)
        self.field = QLineEdit()
        self.field.setMaxLength(4096)
        self.field.setPlaceholderText(tr("Cerca nel documento…"))
        self.field.setClearButtonEnabled(True)
        self.field.setMinimumWidth(38)
        self.field.installEventFilter(self)
        row.addWidget(self.field, 1)
        self.status = QLabel()
        self.status.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.status)
        for action in (window.a_find_prev, window.a_find_next):
            self.button().setDefaultAction(action)
        self.ocr = self.button("ocr", tr("OCR temporaneo per la ricerca…"),
                               lambda: window.recognize_text(temporary=True))
        self.ocr.hide()
        self.results = self.button("sidebar", tr("Elenco dei risultati"), self.toggle_results)
        self.more = self.button("filters", tr("Opzioni di ricerca"), self.options_menu)
        self.more.setToolTip(tr("Opzioni di ricerca") + " (Ctrl+Alt+F)")
        self.button("close", tr("Chiudi ricerca"), window.close_search)
        self.menu = QMenu(self)
        self.menu.aboutToHide.connect(self.field.setFocus)
        self.escape = QShortcut(QKeySequence("Esc"), self)
        self.escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.escape.activated.connect(window.close_search)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 12, 38, 72))
        self.setGraphicsEffect(shadow)
        self.animation = QPropertyAnimation(shadow, b"blurRadius", self)
        self.animation.setDuration(145)
        self.animation.setStartValue(2.)
        self.animation.setEndValue(20.)

    def button(self, glyph=None, title="", callback=None):
        button = QToolButton()
        button.setIconSize(QSize(17, 17))
        button.setFixedSize(30, 30)
        if glyph:
            button.setProperty("glyph", glyph)
            button.setIcon(icon(glyph))
            button.setToolTip(title)
            button.setAccessibleName(title)
            button.clicked.connect(callback)
        self.layout().addWidget(button)
        return button

    def attach(self, tab):
        if self.tab is not tab:
            self.menu.close()
            for widget in self._watched:
                widget.removeEventFilter(self)
            self.tab = tab
            self.offset = None
            self._watched = []
            if tab:
                widget = tab.viewer.viewport()
                while widget and widget != self.host:
                    self._watched.append(widget)
                    widget.installEventFilter(self)
                    widget = widget.parentWidget()
        self.setVisible(bool(tab and tab._search_open))
        if self.isVisible():
            self.reveal_match()

    def showEvent(self, event):
        super().showEvent(event)
        self.grip.setPixmap(icon("search").pixmap(QSize(20, 20), self.devicePixelRatioF()))
        self.raise_()
        self.position_bar()
        self.animation.start()

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.grip:
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self.drag = event.globalPosition().toPoint() - self.mapToGlobal(QPoint())
                self.grip.setCursor(Qt.CursorShape.ClosedHandCursor)
                return True
            if kind == QEvent.Type.MouseMove and self.drag is not None:
                self.offset = self.tab.viewer.viewport().mapFromGlobal(event.globalPosition().toPoint()-self.drag)
                self.position_bar()
                return True
            if kind == QEvent.Type.MouseButtonRelease:
                self.grip.setCursor(Qt.CursorShape.OpenHandCursor)
                self.drag = None
        elif watched is self.field and kind == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.host._search_step(-1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
                return True
        elif kind in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show) and self.isVisible():
            self._position_timer.start(0)
        return super().eventFilter(watched, event)

    def position_bar(self):
        if not self.tab or self.isHidden():
            return
        view = self.tab.viewer
        port = view.viewport()
        area = QRect(port.mapTo(self.host, QPoint()), port.size()).adjusted(10, 10, -10, -10)
        width = min(535, max(210, area.width()))
        self.status.setVisible(width >= 360)
        self.status.setMaximumWidth(max(105, width-285))
        self.results.setVisible(width >= 312)
        self.grip.setVisible(width >= 268)
        self.resize(width, self.sizeHint().height())
        pos = (area.topLeft()+self.offset-QPoint(10, 10) if self.offset is not None else
               QPoint(area.right()-self.width()+1, area.top()))
        pos.setX(max(area.left(), min(pos.x(), area.right()-self.width()+1)))
        pos.setY(max(area.top(), min(pos.y(), area.bottom()-self.height()+1)))
        self.move(pos)

    def reveal_match(self):
        self.position_bar()
        tab = self.tab
        if not tab or self.isHidden() or not 0 <= tab._selected_search < tab.search_model.count():
            return
        hit = tab.search_model.resultAtIndex(tab._selected_search)
        port = tab.viewer.viewport()
        transform = tab.viewer.page_transform(hit.page())
        for rect in hit.rectangles():
            target = transform.mapRect(rect).toAlignedRect().translated(port.mapTo(self.host, QPoint()))
            if self.geometry().intersects(target):
                origin = port.mapTo(self.host, QPoint())
                bottom = origin.y()+port.height()-self.height()-10
                self.move(self.x(), bottom if target.bottom() < bottom else origin.y()+10)
                break

    def toggle_results(self):
        tab = self.tab
        if tab.sidebar.currentWidget() == tab.results and not tab.sidebar.isHidden():
            tab.sidebar.setCurrentWidget(tab.thumbs)
        else:
            tab.sidebar.show()
            tab.sidebar.setCurrentWidget(tab.results)
            tab.results.scrollTo(tab.results.currentIndex())

    def options_menu(self):
        tab = self.tab
        if not tab:
            return
        menu = self.menu
        menu.clear()
        model = tab.search_model

        def check(parent, label, checked, slot):
            action = parent.addAction(label)
            action.setCheckable(True)
            action.setChecked(checked)
            # Compiled slots may receive the zero-argument overload of triggered.
            action.triggered.connect(lambda: slot(action.isChecked()))

        def option(key, checked):
            model.options[key] = checked
            self.host._apply_search()

        def scope(key):
            if key == "range":
                spec, ok = QInputDialog.getText(self, tr("Intervallo di pagine"),
                    tr("Esempio: 1,3-5"), text=",".join(str(p+1) for p in model.range_pages))
                if not ok:
                    return
                try:
                    model.range_pages = parse_page_range(spec, tab.count)
                except PDFOperationError as exc:
                    QMessageBox.warning(self, tr("Pagine non valide"), str(exc))
                    return
            model.scope = key
            self.host._apply_search()

        def highlight(checked):
            for owner in self.host._search_tabs():
                owner.search_model.highlight_all = checked
                owner.viewer.viewport().update()

        scopes = menu.addMenu(tr("Cerca in"))
        for key, label in (("document", tr("Documento corrente")), ("page", tr("Pagina corrente")),
                           ("range", tr("Intervallo di pagine")), ("all", tr("Tutti i PDF aperti"))):
            check(scopes, label, model.scope == key, lambda _, k=key: scope(k))
        extras = menu.addMenu(tr("Includi nella ricerca"))
        for key, label in (("notes", tr("Note")), ("fields", tr("Valori dei moduli")),
                           ("bookmarks", tr("Segnalibri"))):
            check(extras, label, model.options.get(key, False), lambda value, k=key: option(k, value))
        menu.addSeparator()
        for key, label in (("case", tr("Maiuscole e minuscole")), ("whole", tr("Parole intere")),
                           ("accents", tr("Ignora accenti")), ("spaces", tr("Uniforma spazi e a capo")),
                           ("hyphens", tr("Riunisci parole spezzate a fine riga")),
                           ("multiple", tr("Più termini separati da ; (max 12)"))):
            check(menu, label, model.options.get(key, False), lambda value, k=key: option(k, value))
        menu.addSeparator()
        check(menu, tr("Evidenzia tutti i risultati"), model.highlight_all, highlight)
        menu.addAction(icon("sidebar"), tr("Elenco dei risultati"), self.toggle_results)
        if model.scope == "all":
            documents = menu.addMenu(tr("Tutti i PDF aperti"))
            for owner in self.host._search_tabs():
                action = documents.addAction(f"{owner.title.replace('&', '&&')}  ({owner.search_model.count()})")
                action.triggered.connect(lambda _=False, t=owner: self.host.tabs.setCurrentIndex(self.host.tabs.indexOf(t)))
        if any(t.search_model.state == "running" for t in self.host._search_tabs()):
            menu.addAction(tr("Interrompi ricerca"), self.host._cancel_search)
        if model.state in ("cancelled", "partial", "error"):
            menu.addAction(tr("Ripeti ricerca"), self.host._apply_search)
        menu.addSection(tr("Documento corrente"))
        ready = model.state == "done" and tab._query == model.query and bool(model.count())
        menu.addAction(icon("highlight"), tr("Aggiungi evidenziazioni al PDF…"),
                       self.host._highlight_search).setEnabled(ready and not tab.editor.encrypted and
                                                               any(r.kind == "text" for r in model.results))
        menu.addAction(icon("extract"), tr("Estrai pagine trovate…"),
                       self.host._extract_search).setEnabled(ready and not tab.editor.encrypted)
        if model.empty_pages and not tab.editor.encrypted:
            menu.addAction(icon("ocr"), tr("OCR temporaneo per la ricerca…"),
                           lambda: self.host.recognize_text(temporary=True))
        menu.popup(self.more.mapToGlobal(QPoint(0, self.more.height()+3)))
