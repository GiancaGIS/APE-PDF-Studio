"""Image creation, stamp settings and selection of individual raster objects."""
from pathlib import Path

from PySide6.QtCore import QDate, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QTransform
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout, QWidget)

from ...core.broker_editor import BrokerEditor
from ...core.localization import tr
from .page_tools import buttons, execute
from ..theme import theme_color


def image_file(parent):
    return QFileDialog.getOpenFileName(parent, tr("Scegli immagine…"), "",
        tr("Immagini PNG e JPEG (*.png *.jpg *.jpeg)"))[0]


def create_pdf(window):
    title = tr("Crea PDF da immagini…")
    files, _ = QFileDialog.getOpenFileNames(window, title, "", tr("Immagini PNG e JPEG (*.png *.jpg *.jpeg)"))
    if not files:
        return
    if len(files) > 100:
        QMessageBox.warning(window, title, tr("Seleziona da 1 a 100 immagini e una destinazione PDF valida."))
        return
    dialog = QDialog(window)
    dialog.resize(480, 360)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(tr("Una pagina A4 per immagine. Trascina per riordinare.")))
    order = QListWidget()
    order.setDragDropMode(order.DragDropMode.InternalMove)
    for path in files:
        item = QListWidgetItem(Path(path).name, order)
        item.setToolTip(path)
        item.setData(Qt.ItemDataRole.UserRole, path)
    layout.addWidget(order)
    buttons(layout, dialog)
    accepted = dialog.exec()
    files = [order.item(i).data(Qt.ItemDataRole.UserRole) for i in range(order.count())]
    dialog.deleteLater()
    if not accepted:
        return
    output, _ = QFileDialog.getSaveFileName(window, title, str(Path(files[0]).with_suffix(".pdf")),
        tr("Documenti PDF (*.pdf)"), options=QFileDialog.Option.DontConfirmOverwrite)
    if output:
        path = window._pdf_output(output)
        if window._output_available(path, None) and window._confirm_overwrite(path):
            if window._run(lambda: execute(window, BrokerEditor, "create_from_images", files, path)):
                window.open_pdf(path)


class StampDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Inserisci timbro"))
        layout = QFormLayout(self)
        self.text = QComboBox()
        self.text.setEditable(True)
        self.text.lineEdit().setMaxLength(46)
        self.text.addItems([tr("APPROVATO"), tr("RESPINTO"), tr("BOZZA"), tr("COPIA"),
                            tr("RISERVATO"), tr("ANNULLATO")])
        self.date = QCheckBox(tr("Aggiungi la data di oggi"))
        self.color = QComboBox()
        for label, rgb in [(tr("Verde"), [20, 119, 72]), (tr("Rosso"), [190, 36, 44]),
                           (tr("Blu"), [24, 84, 166]), (tr("Nero"), [22, 22, 22])]:
            self.color.addItem(label, rgb)
        layout.addRow(tr("Testo"), self.text)
        layout.addRow(tr("Colore"), self.color)
        layout.addRow(self.date)
        image = QPushButton(tr("Usa un'immagine come timbro…"))
        image.clicked.connect(self.choose)
        layout.addRow(image)
        self.path = None
        buttons(layout, self)

    def choose(self):
        self.path = image_file(self)
        if self.path:
            self.accept()

    def arguments(self):
        if self.path:
            return ("prepare_signature", self.path)
        text = self.text.currentText().strip()
        if self.date.isChecked():
            text += "  " + QDate.currentDate().toString("dd/MM/yyyy")
        return "prepare_stamp", text, self.color.currentData()


class Canvas(QWidget):
    def __init__(self, dialog, tab):
        super().__init__(dialog)
        self.dialog = dialog
        self.setMinimumSize(250, 280)
        size = tab.pdf.pagePointSize(tab.page)
        self.image = tab.pdf.render(tab.page, size.scaled(1200, 1200, Qt.AspectRatioMode.KeepAspectRatio).toSize())
        self.origin = None

    def scale(self):
        return min(self.width()/self.dialog.w, self.height()/self.dialog.h)

    def offset(self):
        return QPointF((self.width() - self.dialog.w*self.scale())/2,
                       (self.height() - self.dialog.h*self.scale())/2)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(self.offset())
        scale = self.scale()
        painter.scale(scale, scale)
        painter.drawImage(QRectF(0, 0, self.dialog.w, self.dialog.h), self.image)
        painter.setPen(QPen(Qt.GlobalColor.darkGray, 1/scale, Qt.PenStyle.DashLine))
        for rect in self.dialog.bounds:
            painter.drawRect(rect)
        target = self.dialog.rect_value()
        index = self.dialog.picker.currentIndex()
        original = self.dialog.bounds[index]
        angle = self.dialog.angle.currentIndex()*90
        if target != original or angle:
            # Use only the sandbox-rendered page for the local drag preview.
            sx, sy = self.image.width()/self.dialog.w, self.image.height()/self.dialog.h
            crop = QRectF(original.x()*sx, original.y()*sy, original.width()*sx, original.height()*sy)
            crop = crop.intersected(QRectF(self.image.rect()))
            if not crop.isEmpty():
                painter.setOpacity(.75)
                sample = self.image.copy(crop.toAlignedRect())
                painter.drawImage(target, sample.transformed(QTransform().rotate(angle)))
                painter.setOpacity(1)
        painter.setPen(QPen(QColor(theme_color("accent")), 2/scale))
        painter.drawRect(target)
        painter.end()

    def mousePressEvent(self, event):
        point = (event.position() - self.offset()) / self.scale()
        if not self.dialog.rect_value().contains(point):
            for i, rect in reversed(list(enumerate(self.dialog.bounds))):
                if rect.contains(point):
                    self.dialog.picker.setCurrentIndex(i)
                    break
        if self.dialog.rect_value().contains(point):
            self.origin = point - self.dialog.rect_value().topLeft()

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            pos = (event.position() - self.offset()) / self.scale() - self.origin
            self.dialog.xpos.setValue(min(pos.x(), self.dialog.w-self.dialog.width_box.value()))
            self.dialog.ypos.setValue(min(pos.y(), self.dialog.h-self.dialog.height_box.value()))

    def mouseReleaseEvent(self, event):
        self.origin = None


class PictureDialog(QDialog):
    def __init__(self, tab, bounds, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Modifica immagine"))
        self.resize(800, 570)
        size = tab.pdf.pagePointSize(tab.page)
        self.w, self.h = size.width(), size.height()
        self.bounds = [QRectF(x, y, r-x, b-y) for x, y, r, b in bounds]
        self.page = tab.page
        layout = QHBoxLayout(self)
        self.canvas = Canvas(self, tab)
        layout.addWidget(self.canvas, 1)
        form = QFormLayout()
        layout.addLayout(form)
        self.picker = QComboBox()
        self.picker.addItems([tr("Immagine {0}", i+1) for i in range(len(bounds))])
        form.addRow(self.picker)
        def field(name, maximum):
            box = QDoubleSpinBox()
            box.setRange(0, maximum)
            box.setSuffix(" pt")
            box.valueChanged.connect(lambda _: self.canvas.update())
            form.addRow(name, box)
            return box
        self.xpos = field("X", self.w)
        self.ypos = field("Y", self.h)
        self.width_box = field(tr("Larghezza"), self.w)
        self.height_box = field(tr("Altezza"), self.h)
        self.angle = QComboBox()
        self.angle.addItems(["0°", "90°", "180°", "270°"])
        self.angle.currentIndexChanged.connect(self.rotate)
        form.addRow(tr("Rotazione"), self.angle)
        self.replace = QPushButton(tr("Sostituisci…"))
        self.replace.clicked.connect(self.choose)
        form.addRow(self.replace)
        delete = QPushButton(tr("Elimina"))
        delete.clicked.connect(self.remove)
        form.addRow(delete)
        self.picker.currentIndexChanged.connect(self.select)
        self.select(0)
        self.deleted = False
        buttons(form, self)

    def rect_value(self):
        return QRectF(self.xpos.value(), self.ypos.value(), self.width_box.value(), self.height_box.value())

    def rotate(self, index):
        if (index - self.previous) % 2:
            rect = self.rect_value()
            self.width_box.setValue(min(rect.height(), self.w - rect.x()))
            self.height_box.setValue(min(rect.width(), self.h - rect.y()))
        self.previous = index
        self.canvas.update()

    def select(self, index):
        self.source = None
        self.replace.setText(tr("Sostituisci…"))
        self.previous = 0
        self.angle.setCurrentIndex(0)
        rect = self.bounds[index].intersected(QRectF(0, 0, self.w, self.h))
        self.xpos.setValue(rect.x())
        self.ypos.setValue(rect.y())
        self.width_box.setValue(rect.width())
        self.height_box.setValue(rect.height())
        self.canvas.update()

    def choose(self):
        path = image_file(self)
        if path:
            self.source = path
            self.replace.setText(tr("Immagine selezionata"))

    def remove(self):
        if QMessageBox.question(self, self.windowTitle(), tr("Eliminare questa immagine?")) == QMessageBox.StandardButton.Yes:
            self.deleted = True
            self.source = None
            self.accept()

    def arguments(self):
        rect = None if self.deleted else list(self.rect_value().getCoords())
        return self.page, self.picker.currentIndex(), rect, self.angle.currentIndex()*90, self.source
