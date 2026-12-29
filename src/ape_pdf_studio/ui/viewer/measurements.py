"""Per-tab measurement controls. All pointer work stays in the viewer."""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QApplication, QBoxLayout, QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel,
                               QMenu, QMessageBox, QSizePolicy, QToolButton)

from ...core.documents.measurements import (LIMITS, MAX_MEASURES, MAX_POINTS, UNITS,
                                             calibration, label)
from ...core.errors import PDFOperationError
from ...core.localization import tr
from ..icons import icon
from .measurement_overlay import draw_loupe, draw_measurement


class Measurements(QObject):
    def __init__(self, tab):
        super().__init__(tab)
        self.tab, self.view = tab, tab.viewer
        self.active = False
        self.records = []
        self.scales = {}
        self.selected = -1
        self.page = 0
        self.points = []
        self.hover = self.press = None
        self.previous_tool = "distance"
        self.names = {
            "distance": tr("Distanza"), "rectangle": tr("Rettangolo"), "polyline": tr("Percorso"),
            "perimeter": tr("Perimetro"), "area": tr("Area"), "angle": tr("Angolo"),
            "calibrate": tr("Calibra")
        }
        self.bar = QFrame(tab)
        self.bar.setObjectName("MeasureBar")
        self.bar.hide()
        layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.bar)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(4)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.bar.setMinimumWidth(0)
        self.bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.bar.installEventFilter(self)
        self.tool = QComboBox()
        for key, name in self.names.items():
            self.tool.addItem(icon("measure_"+key), name, key)
        self.tool.setAccessibleName(tr("Tipo di misura"))
        self.tool.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.tool.currentIndexChanged.connect(self._tool_changed)
        row.addWidget(self.tool)
        self.units = QComboBox()
        self.units.addItems(list(UNITS))
        self.units.setCurrentText("cm")
        self.units.setAccessibleName(tr("Unità di misura"))
        self.units.currentTextChanged.connect(self._refresh)
        row.addWidget(self.units)
        self.scale = QComboBox()
        self.scale.setAccessibleName(tr("Scala della pagina"))
        self.scale.setToolTip(tr("Scala della pagina"))
        self.scale.setMinimumContentsLength(8)
        self.scale.setMinimumWidth(90)
        self.scale.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.scale.activated.connect(self._scale_changed)
        row.addWidget(self.scale)
        self.controls = QHBoxLayout()
        layout.addLayout(self.controls, 1)
        self.loupe = self._button("search", tr("Lente di precisione 3×"), self.view.viewport().update)
        self.loupe.setCheckable(True)
        self.loupe.setChecked(True)
        self.summary = QLabel()
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.controls.addWidget(self.summary, 1)
        self.history = self._button("sidebar", tr("Misure temporanee"), self._show_history)
        self.menu = QMenu(self.bar)
        self.copy = self._button("copy", tr("Copia misura"), self.copy_selected)
        self.remove = self._button("delete", tr("Elimina misura"), self.delete_selected)
        self.save = self._button("save", tr("Aggiungi quote al PDF"), self.persist)
        self.save.setText(tr("Aggiungi quote al PDF"))
        self.close = self._button("close", tr("Chiudi misurazione"), self.deactivate)
        self.view.installEventFilter(self)
        self.view.viewport().installEventFilter(self)
        tab.page_changed.connect(self._page_changed)
        self._refresh()

    def _button(self, glyph, title, callback):
        button = QToolButton(self.bar)
        button.setIcon(icon(glyph))
        button.setIconSize(QSize(18, 18))
        button.setProperty("glyph", glyph)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.clicked.connect(lambda: callback())
        self.controls.addWidget(button)
        return button

    @property
    def kind(self):
        return self.tool.currentData()

    @property
    def unit(self):
        return self.units.currentText()

    def factor(self, page):
        return self.scales.get(page, 1.)

    def toggle(self):
        if self.active:
            self.deactivate()
            return
        if self.tab.form_designer.isVisible() or not self.tab.signature.finish():
            return
        if not self.tab.inline_form.finish() or not self.tab.inline_text.deactivate():
            return
        if self.tab.ink.active and not self.tab.ink.deactivate():
            return
        self.active = True
        self.view._cancel_note_drag()
        self.view._cancel_placement()
        self.view.clear_selection()
        self.view.search_scroll.stop()
        self.view.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self.page = self.tab.page
        self.bar.show()
        self.view.setFocus()
        self._refresh()
        self._help()
        self.tab.changed.emit()

    def deactivate(self):
        if not self.active:
            return
        self.active = False
        self._reset()
        self.bar.hide()
        self.menu.close()
        self.view.viewport().unsetCursor()
        self.tab.changed.emit()

    def document_changed(self):
        self._reset()
        self.records.clear()
        self.scales.clear()
        self.selected = -1
        self._refresh()

    def _reset(self):
        self.points.clear()
        self.press = self.hover = None
        self.view.viewport().update()

    def _page_changed(self, page, _count):
        if self.active and not self.points and self.page != page:
            self.page = page
            if self.selected >= 0 and self.records[self.selected]["page"] != page:
                self.selected = -1
            self.hover = None
            self._refresh()

    def _refresh(self):
        factor = self.factor(self.page)
        with QSignalBlocker(self.scale):
            self.scale.clear()
            for value in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000):
                self.scale.addItem(f"1:{value}", value)
            if self.scale.findData(factor) < 0:
                self.scale.addItem(f"1:{factor:.8g}", factor)
            self.scale.setCurrentIndex(self.scale.findData(factor))
            self.scale.addItem(tr("Personalizza…"), "custom")
            self.scale.addItem(tr("Calibra"), "calibrate")
        self.scale.setToolTip(tr("Scala pagina {0} · 1:{1}", self.page+1, f"{factor:.10g}"))
        selected = 0 <= self.selected < len(self.records)
        self.copy.setEnabled(selected)
        self.remove.setEnabled(selected)
        self.history.setEnabled(bool(self.records))
        self.save.setEnabled(bool(self.records) and not self.tab.editor.encrypted and not self.points)
        size = self.tab.pdf.pagePointSize(self.page)
        width, height = size.width()*2.54/72, size.height()*2.54/72
        paper = tr("Pagina {0} · {1} × {2} cm", self.page+1, f"{width:.2f}", f"{height:.2f}")
        text = self._label(self.records[self.selected]) if selected else paper
        self.summary.setText(text)
        self.summary.setToolTip(paper + "\n" + tr("Le misure sono temporanee finché non aggiungi le quote al PDF."))
        self.view.viewport().update()

    def _scale_changed(self, index):
        value = self.scale.itemData(index)
        if value == "calibrate":
            self.tool.setCurrentIndex(self.tool.findData("calibrate"))
        else:
            if value == "custom":
                value, ok = QInputDialog.getDouble(self.bar, tr("Scala della pagina"),
                    tr("Fattore di scala (per 1:50 inserisci 50)"), self.factor(self.page), .000001, 1e6, 6)
                if not ok:
                    self._refresh()
                    return
            self.scales[self.page] = value
        self._refresh()
        self.view.setFocus()

    def _tool_changed(self):
        self._reset()
        if self.kind != "calibrate":
            self.previous_tool = self.kind
        self._refresh()
        self._help()
        self.view.setFocus()

    def _help(self):
        if self.kind == "angle":
            message = tr("Fai clic su tre punti. Il secondo è il vertice dell’angolo.")
        elif self.kind in ("area", "perimeter", "polyline"):
            message = tr("Fai clic sui vertici. Doppio clic o Invio per terminare, Backspace per correggere.")
        elif self.kind == "calibrate":
            message = tr("Traccia un segmento di lunghezza nota per calibrare questa pagina.")
        else:
            message = tr("Trascina o scegli due punti. Tieni premuto Maiusc per vincolare la direzione.")
        self.tab.message.emit(message)
        self.tool.setToolTip(message)

    def _label(self, record):
        # Finalized paths have already passed the intersection check.
        return label(record["kind"], record["points"], self.unit, self.factor(record["page"]), preview=True)

    def copy_selected(self):
        if self.selected >= 0:
            QApplication.clipboard().setText(self._label(self.records[self.selected]))
            self.tab.message.emit(tr("Misura copiata."))

    def delete_selected(self):
        if self.selected >= 0:
            self.records.pop(self.selected)
            self.selected = min(self.selected, len(self.records)-1)
            self._refresh()

    def _show_history(self):
        self.menu.clear()
        for index, record in enumerate(self.records):
            title = tr("Pagina {0} · {1} · {2}", record["page"]+1, self.names[record["kind"]], self._label(record))
            action = self.menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(index == self.selected)
            action.triggered.connect(lambda _=False, i=index: self._select(i))
        self.menu.addSeparator()
        self.menu.addAction(tr("Elimina tutte le misure temporanee"), self.clear)
        self.menu.popup(self.history.mapToGlobal(self.history.rect().bottomLeft()))

    def _select(self, index):
        self._reset()
        self.selected = index
        self.page = self.records[index]["page"]
        self.tab.jump_to_page(self.page)
        self._refresh()
        self.view.setFocus()

    def clear(self):
        self.records.clear()
        self.selected = -1
        self._reset()
        self._refresh()

    def persist(self):
        if not self.records or self.tab.editor.encrypted or self.points:
            return
        revision = self.tab.editor.path
        rows = [dict(row, unit=self.unit, scale=self.factor(row["page"])) for row in self.records]
        text = tr("Aggiungere al PDF tutte le {0} quote come annotazioni stampabili? Puoi annullare con Ctrl+Z.", len(rows))
        info = self.tab.editor.document_info
        if info.signatures or info.pdfa:
            text += "\n" + tr("La modifica può invalidare le firme digitali o la conformità PDF/A.")
        if QMessageBox.question(self.bar, tr("Aggiungi quote al PDF"), text,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            try:
                scales = self.scales.copy()
                self.tab.apply_edit("add_measurements", rows, revision)
                self.scales = scales
                self._refresh()
                self.tab.message.emit(tr("Quote aggiunte. Salva il PDF per conservarle."))
            except PDFOperationError as exc:
                QMessageBox.warning(self.bar, tr("Aggiungi quote al PDF"), str(exc))

    def _finish(self):
        kind = self.kind
        points = self.points.copy()
        if kind == "calibrate":
            self._reset()
            self._refresh()
            length, ok = QInputDialog.getDouble(self.bar, tr("Calibra"),
                tr("Lunghezza reale del segmento ({0})", self.unit), 1., .000001, 1e9, 6)
            if ok:
                try:
                    self.scales[self.page] = calibration(points, length, self.unit)
                except PDFOperationError as exc:
                    self.tab.message.emit(str(exc))
                    return
            self.tool.setCurrentIndex(self.tool.findData(self.previous_tool))
            return
        try:
            label(kind, points, self.unit, self.factor(self.page))
        except PDFOperationError as exc:
            self.tab.message.emit(str(exc))
            if kind in ("distance", "rectangle", "angle"):
                self._reset()
                self._refresh()
            return
        if len(self.records) >= MAX_MEASURES or sum(len(r["points"]) for r in self.records)+len(points) > MAX_POINTS:
            self.tab.message.emit(tr("Limite raggiunto. Elimina o salva le misure temporanee."))
            self._reset()
            self._refresh()
            return
        self.records.append(dict(page=self.page, kind=kind, points=points))
        self.selected = len(self.records)-1
        self._reset()
        self._refresh()

    def _point(self, event):
        position = event.position()
        hit = self.view.point_on_page(position)
        # A drag can end just outside the paper. Keep it on its original page
        # and clamp to the crop box, without joining two different pages.
        if (not hit and self.press is not None and self.points and self.kind in ("distance", "rectangle", "calibrate")
                and self.page in self.view.page_rects()):
            inverse, valid = self.view.page_transform(self.page).inverted()
            if valid:
                hit = self.page, inverse.map(position)
        if not hit or (self.points and hit[0] != self.page):
            return None
        page, point = hit
        size = self.tab.pdf.pagePointSize(page)
        x, y = min(size.width(), max(0., point.x())), min(size.height(), max(0., point.y()))
        if self.points and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            a, b = self.points[-1]
            if self.kind == "rectangle":
                side = min(abs(x-a), abs(y-b))
                x, y = a+math.copysign(side, x-a), b+math.copysign(side, y-b)
            elif abs(x-a) >= abs(y-b):
                y = b
            else:
                x = a
        return page, (x, y)

    def _append(self, hit):
        page, point = hit
        if not self.points:
            self.page = page
            self.selected = -1
            self._refresh()
        elif math.dist(self.points[-1], point) < 1e-6:
            return
        if (self.kind in ("perimeter", "area") and len(self.points) >= 3 and
                math.dist(self.points[0], point)*self.view.page_transform(page).m11() <= 5):
            self._finish()
            return
        if len(self.points) >= 256:
            self.tab.message.emit(tr("Limite raggiunto. Elimina o salva le misure temporanee."))
            return
        self.points.append(point)
        self.save.setEnabled(False)
        if len(self.points) == LIMITS.get(self.kind, (2, 2))[1]:
            self._finish()
        self.view.viewport().update()

    def eventFilter(self, watched, event):
        if not self.active:
            return False
        kind = event.type()
        if watched is self.bar:
            if kind in (QEvent.Type.Resize, QEvent.Type.Show):
                self.bar.layout().setDirection(QBoxLayout.Direction.TopToBottom if self.bar.width() < 560
                                                else QBoxLayout.Direction.LeftToRight)
                self.save.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if self.bar.width() > 970
                                             else Qt.ToolButtonStyle.ToolButtonIconOnly)
            return False
        if kind == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                if not self.points:
                    self.deactivate()
                else:
                    self._reset()
                    self._refresh()
            elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                if self.points:
                    self.points.pop()
                    self._refresh()
                else:
                    self.delete_selected()
            elif key in (Qt.Key.Key_Enter, Qt.Key.Key_Return) and self.points:
                if len(self.points) >= LIMITS.get(self.kind, (2, 2))[0]:
                    self._finish()
            elif event.matches(QKeySequence.StandardKey.Copy):
                self.copy_selected()
            else:
                return False
            return True
        if watched is not self.view.viewport():
            return False
        if kind in (QEvent.Type.Hide, QEvent.Type.UngrabMouse):
            self.press = None
        if kind in (QEvent.Type.Hide, QEvent.Type.Leave, QEvent.Type.Wheel):
            self.hover = None
            self.view.viewport().update()
        if kind == QEvent.Type.ContextMenu:
            return True
        if kind == QEvent.Type.MouseMove and self.view._pan_position is None:
            self.hover = self._point(event)
            self.view.viewport().update()
            return True
        if kind == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            if self.points and self.kind in ("perimeter", "area", "polyline"):
                hit = self._point(event)
                if hit:
                    self._append(hit)
                if len(self.points) >= LIMITS[self.kind][0]:
                    self._finish()
            return True
        if kind == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.RightButton:
                self._reset()
                self._refresh()
                return True
            if event.button() == Qt.MouseButton.LeftButton:
                self.view.setFocus()
                self.view.search_scroll.stop()
                hit = self._point(event)
                if hit:
                    self.press = event.position()
                    self.hover = hit
                    self._append(hit)
                return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if (self.press is not None and len(self.points) == 1 and
                    self.kind in ("distance", "rectangle", "calibrate") and
                    (event.position()-self.press).manhattanLength() >= 3):
                hit = self._point(event)
                if hit:
                    self._append(hit)
            self.press = None
            return True
        return False

    def paint(self, painter, page, transform, viewport):
        for index, record in enumerate(self.records):
            if record["page"] == page:
                draw_measurement(painter, transform, viewport, record["kind"], record["points"],
                                 self._label(record), index == self.selected)
        if self.points and self.page == page:
            points = self.points.copy()
            if self.hover and self.hover[0] == page and self.hover[1] != points[-1]:
                points.append(self.hover[1])
            kind = "distance" if self.kind == "calibrate" else self.kind
            try:
                caption = label(kind, points, self.unit, self.factor(page), preview=True)
            except PDFOperationError:
                caption = ""
            draw_measurement(painter, transform, viewport, kind, points, caption, live=True)

    def paint_loupe(self, painter, vectors):
        if self.hover and self.loupe.isChecked():
            page, point = self.hover
            if page in self.view.page_rects():
                position = self.view.page_transform(page).map(QPointF(*point))
                draw_loupe(painter, self.view, page, position, vectors)
