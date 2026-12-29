"""Desktop shell: tabbed reading and explicit non-destructive editing."""
from __future__ import annotations

from pathlib import Path
from ..core.user_paths import user_path, same_file
from .. import __author__, __version__

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QMenu,
    QProgressDialog,
    QPushButton,
    QStackedWidget,
    QToolBar,
    QToolButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.editor import PDFOperationError, PDFPasswordRequired, parse_page_range
from .viewer.document_tab import DocumentTab
from .viewer.document_tabs import DocumentTabs
from .exports import DocxExportJob, export_page_image
from .dialogs.compression import CompressionDialog, CompressedPdfExportJob
from .icons import application_icon, icon
from .tool_grid import grid_button
from .viewer.page_number import PageNumberEdit
from .dialogs.settings_dialog import SettingsDialog
from .theme import DEFAULT_MODE, DEFAULT_THEME, apply_theme, normalize_mode, normalize_theme, theme_color
from .toast import CompletionToast, UpdateToast
from .dialogs.content_dialogs import NoteDialog, TextEditDialog
from .dialogs.split_dialog import SplitDialog
from .dialogs.document_tools import BlankPageDialog, WatermarkDialog, EditProgress
from .dialogs.attachments_dialog import AttachmentsDialog
from .printing.dialog import PrintDialog
from .dialogs.ocr import OcrDialog, OcrJob
from .language import configure_language
from .dialogs.licenses_dialog import LicensesDialog, software_disclaimer
from .updates.updates_dialog import UpdatesDialog
from .updates.update_checker import UpdateChecker
from .updates.update_installer import UpdateInstaller
from ..core.security.pdf_links import allowed_url
from ..core.localization import normalize_language, tr
from ..preferences import application_settings, saved_language
from ..core.updates import AUTO_INSTALL_KEY
from ..core.windows_update import installation_scope


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("APEMainWindow")
        self.settings = application_settings()
        self.language_name = configure_language(QApplication.instance(), saved_language(self.settings))
        self.appearance_mode = normalize_mode(self.settings.value("ui/appearance", DEFAULT_MODE))
        self.theme_name = apply_theme(QApplication.instance(), self.settings.value("ui/theme", DEFAULT_THEME),
                                      self.appearance_mode)
        self.setWindowTitle("APE PDF Studio")
        self.setWindowIcon(application_icon())
        self.setMinimumSize(900, 620)
        self.resize(1400, 880)
        self.setAcceptDrops(True)
        self._doc_actions: list[QAction] = []
        self._edit_actions: list[QAction] = []
        self._export_job = None
        self._compression_job = None
        self._ocr_job = None
        self._ocr_tab = None
        self._page_context = None
        self.close_guard = None

        self.tabs = DocumentTabs()
        self.tabs.currentChanged.connect(self._update_state)
        self.tabs.tabCloseRequested.connect(self.close_tab)

        self.stack = QStackedWidget()
        self.welcome = self._make_welcome()
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.tabs)
        self.setCentralWidget(self.stack)
        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_searchbar()
        self._build_navigation()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self._apply_search)
        self.statusBar().showMessage(tr("Pronto — trascina un PDF qui oppure premi Ctrl+O"))
        self._update_state()
        self._restore_window()
        self.toast = CompletionToast(self)
        self.update_toast = UpdateToast(self, self.toast)
        self.update_toast.install_requested.connect(self._start_update_install)
        self.update_checker = UpdateChecker(self)
        self.update_checker.completed.connect(self._startup_update_finished)
        self.update_checker.failed.connect(self._startup_update_failed)
        self._startup_requested = False
        self._startup_pending = False
        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.timeout.connect(self._check_startup_update)
        self._update_install_job = None
        self._update_progress = None
        self._install_on_close = False
        QApplication.styleHints().colorSchemeChanged.connect(
            self._system_appearance_changed, Qt.ConnectionType.QueuedConnection)

    def _make_welcome(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Welcome")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(40, 24, 40, 24)
        outer.addStretch()
        card = QFrame()
        card.setObjectName("StartCard")
        card.setMinimumWidth(440)
        card.setMaximumWidth(520)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(32, 30, 32, 28)
        layout.setSpacing(14)
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(36)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(40, 52, 70, 24))
        card.setGraphicsEffect(shadow)
        brand = QHBoxLayout()
        badge = QLabel()
        badge.setObjectName("AppBadge")
        badge.setFixedSize(48, 48)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setPixmap(application_icon().pixmap(48, 48))
        self.welcome_badge = badge
        brand.addWidget(badge)
        brand_name = QLabel("APE PDF STUDIO")
        brand_name.setObjectName("BrandName")
        brand.addWidget(brand_name, 1)
        layout.addLayout(brand)
        title = QLabel(tr("Il tuo spazio PDF"))
        title.setObjectName("StartTitle")
        caption = QLabel(tr("Trascina un documento qui oppure scegli un file."))
        caption.setObjectName("Caption")
        caption.setWordWrap(True)
        button = QPushButton(tr("Scegli documento…"))
        button.setMinimumHeight(40)
        button.setObjectName("Primary")
        button.setProperty("glyph", "open")
        button.setIconSize(QSize(21, 21))
        button.setIcon(icon("open", theme_color("on_accent")))
        button.clicked.connect(self.open_dialog)
        layout.addWidget(title)
        layout.addWidget(caption)
        layout.addWidget(button)
        create = QPushButton(icon("image"), tr("Crea PDF da immagini…"))
        create.setIconSize(QSize(20, 20))
        create.setProperty("glyph", "image")
        create.clicked.connect(lambda: self.a_create_images.trigger())
        layout.addWidget(create)
        self.recent_layout = QVBoxLayout()
        self.recent_layout.setSpacing(4)
        layout.addLayout(self.recent_layout)
        self._refresh_recent()
        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch()
        return page

    def _refresh_recent(self):
        while self.recent_layout.count():
            item = self.recent_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        paths = self.settings.value("recent/files", []) or []
        if isinstance(paths, str):
            paths = [paths]
        self.recent_files = [str(path) for path in paths if Path(path).is_file()][:5]
        if self.recent_files:
            title = QLabel(tr("DOCUMENTI RECENTI"))
            title.setObjectName("Accent")
            self.recent_layout.addWidget(title)
        for path in self.recent_files[:3]:
            button = QPushButton(Path(path).name)
            button.setObjectName("RecentFile")
            button.setIcon(icon("page"))
            button.setProperty("glyph", "page")
            button.setToolTip(path)
            button.clicked.connect(lambda checked=False, value=path: self.open_pdf(Path(value)))
            self.recent_layout.addWidget(button)

    def _remember_file(self, path):
        paths = [str(path)] + [p for p in self.recent_files if p != str(path)]
        self.settings.setValue("recent/files", paths[:5])
        self._refresh_recent()

    def _action(self, name, callback, shortcut=None, *, doc=False, edit=False) -> QAction:
        action = QAction(name, self)
        action.triggered.connect(callback)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        if edit:
            self._edit_actions.append(action)
        elif doc:
            self._doc_actions.append(action)
        return action

    def _build_actions(self) -> None:
        self.a_settings = self._action(tr("Preferenze…"), self.show_settings, "Ctrl+,")
        self.a_updates = self._action(tr("Verifica aggiornamenti…"), self.show_updates)
        self.a_about = self._action(tr("Informazioni"), self.about)
        self.a_licenses = self._action(tr("Licenze e codice sorgente"), self.show_licenses)
        self.a_open = self._action(tr("Apri PDF…"), self.open_dialog, "Ctrl+O")
        from .dialogs.picture_tools import create_pdf
        self.a_create_images = self._action(tr("Crea PDF da immagini…"), lambda: create_pdf(self))
        self.a_organize = self._action(tr("Organizza pagine"), lambda: self.page_tool("organize"), edit=True)
        self.a_number = self._action(tr("Numera pagine"), lambda: self.page_tool("number_pages"), edit=True)
        self.a_bookmarks = self._action(tr("Gestisci segnalibri"), lambda: self.page_tool("update_bookmarks"), edit=True)
        self.a_image = self._action(tr("Inserisci immagine"), lambda: self.page_tool("image"), edit=True)
        self.a_stamp = self._action(tr("Inserisci timbro"), lambda: self.page_tool("stamp"), edit=True)
        self.a_edit_image = self._action(tr("Modifica immagine"), lambda: self.page_tool("edit_picture"), edit=True)
        self.a_close = self._action(tr("Chiudi scheda"), self.close_current, "Ctrl+W", doc=True)
        self.a_save = self._action(tr("Salva con nome…"), self.save_as, "Ctrl+Shift+S", edit=True)
        self.a_save_current = self._action(tr("Salva"), self.save, "Ctrl+S", edit=True)
        self.a_print = self._action(tr("Stampa…"), self.print_document, "Ctrl+P", doc=True)
        self.a_extract = self._action(tr("Estrai pagine…"), self.extract_pages, "Ctrl+E", edit=True)
        self.a_split = self._action(tr("Dividi PDF…"), self.split_pdf, edit=True)
        self.a_export_image = self._action(tr("Esporta pagina come immagine…"), self.export_image, edit=True)
        self.a_export_docx = self._action(tr("Esporta tutto il PDF in Word…"), self.export_docx, edit=True)
        self.a_export_compressed = self._action(tr('Esporta PDF compresso…'), self.export_compressed, edit=True)
        self.a_exit = self._action(tr("Esci"), self.close, "Ctrl+Q")
        self.a_undo = self._action(tr("Annulla modifica"), self.undo, "Ctrl+Z", edit=True)
        self.a_redo = self._action(tr("Ripristina modifica"), self.redo, "Ctrl+Y", edit=True)
        self.a_rotate = self._action(tr("Ruota pagina +90°"), lambda: self._edit("rotate", self.current.page, 90), "Ctrl+R", edit=True)
        self.a_rotate_ccw = self._action(tr("Ruota pagina -90°"), lambda: self._edit("rotate", self.current.page, -90), edit=True)
        self.a_delete = self._action(tr("Elimina pagina…"), self.delete_page, "Ctrl+Shift+Delete", edit=True)
        self.a_up = self._action(tr("Sposta pagina su"), lambda: self._edit("move", self.current.page, -1), edit=True)
        self.a_down = self._action(tr("Sposta pagina giù"), lambda: self._edit("move", self.current.page, 1), edit=True)
        self.a_insert = self._action(tr("Inserisci altro PDF…"), self.insert_pdf, edit=True)
        self.a_attachments = self._action(tr("Allegati PDF…"), self.manage_attachments, edit=True)
        self.a_blank = self._action(tr('Inserisci pagina bianca…'), self.insert_blank, edit=True)
        self.a_watermark = self._action(tr('Aggiungi filigrana…'), self.add_watermark, edit=True)
        self.a_signature = self._action(tr('Aggiungi firma da immagine…'), lambda: self.current.signature.choose(), edit=True)
        self.a_draw = self._action(tr('Disegna a mano libera'), lambda: self.current.ink.toggle(), edit=True)
        self.a_draw.setCheckable(True)
        self.a_measure = self._action(tr("Misura"), lambda: self.current.measurements.toggle(), "Ctrl+Shift+M", doc=True)
        self.a_measure.setCheckable(True)
        self.a_note = self._action(tr("Aggiungi nota…"), self.add_note, "Ctrl+M", edit=True)
        self.a_edit_text = self._action(tr("Modifica testo…"), lambda: self.current.inline_text.toggle(), edit=True)
        self.a_edit_text.setCheckable(True)
        self.a_ocr = self._action(tr("Riconosci testo (OCR)…"), self.recognize_text, edit=True)
        self.a_form = self._action(tr("Compila modulo"), self.fill_form, "Ctrl+Shift+F", doc=True)
        self.a_prepare_form = self._action(tr("Prepara modulo…"), self.prepare_form, doc=True)
        self.a_detect_form = self._action(tr("Riconosci campi nella pagina"), self.detect_form, edit=True)
        self.a_prev = self._action(tr("Pagina precedente"), lambda: self._navigate(-1), "PgUp", doc=True)
        self.a_next = self._action(tr("Pagina successiva"), lambda: self._navigate(+1), "PgDown", doc=True)
        self.a_zoom_in = self._action(tr("Ingrandisci"), lambda: self.current.zoom_in(), "Ctrl++", doc=True)
        self.a_zoom_out = self._action(tr("Riduci"), lambda: self.current.zoom_out(), "Ctrl+-", doc=True)
        self.a_fit_width = self._action(tr("Adatta larghezza"), lambda: self.current.fit_width(), doc=True)
        self.a_fit_page = self._action(tr("Adatta pagina"), lambda: self.current.fit_page(), doc=True)
        self.a_vector = self._action(tr("Preferisci resa vettoriale"), self.toggle_vector, doc=True)
        self.a_vector.setCheckable(True)
        self.a_vector.setChecked(True)
        self.a_find = self._action(tr("Cerca testo"), self.focus_search, "Ctrl+F", doc=True)
        self.a_find_next = self._action(tr("Risultato successivo"), lambda: self._search_step(1), "F3", doc=True)
        self.a_find_prev = self._action(tr("Risultato precedente"), lambda: self._search_step(-1), "Shift+F3", doc=True)
        self.a_copy = self._action(tr("Copia testo"), lambda: self.current.viewer.copy_selection(), doc=True)
        self.a_highlight = self._action(tr("Evidenzia"), lambda: self.markup("highlight"), edit=True)
        self.a_underline = self._action(tr("Sottolinea"), lambda: self.markup("underline"), edit=True)
        self.a_sidebar = self._action(tr("Pannello laterale"), self.toggle_sidebar, doc=True)
        self.a_reunite_tabs = self._action(tr("Riunisci tutte le schede"), self.tabs.reunite)
        self.a_info = self._action(tr("Proprietà documento…"), lambda: self.current.notice.show_details(), "Ctrl+I", doc=True)
        icon_names = {"open": "open", "save_current": "save", "save": "save", "print": "print", "undo": "undo", "redo": "redo",
                      "rotate": "rotate_right", "rotate_ccw": "rotate", "up": "up", "down": "down",
                      "delete": "delete", "note": "note", "copy": "copy", "edit_text": "edit_text",
                      "highlight": "highlight", "underline": "underline", "insert": "insert", "extract": "extract", "split": "split",
                      "blank": "blank", "watermark": "watermark", "draw": "draw", "signature": "signature", "attachments": "attachment",
                      "settings": "tools", "close": "close", "export_docx": "extract",
                      "exit": "exit", "reunite_tabs": "reunite", "updates": "updates", "about": "info", "licenses": "form",
                      "organize": "organize", "number": "number", "bookmarks": "bookmark", "stamp": "stamp",
                      "image": "image", "edit_image": "edit_image", "create_images": "image", "export_image": "image",
                      "ocr": "ocr", "form": "form", "prepare_form": "prepare_form", "detect_form": "search",
                      "export_compressed": "compress", "measure": "measure_distance",
                      "prev": "prev", "next": "next", "zoom_out": "minus", "zoom_in": "plus",
                      "fit_width": "width", "fit_page": "fit_page", "find": "search", "find_prev": "up", "find_next": "down", "sidebar": "sidebar", "info": "info"}
        for name, glyph in icon_names.items():
            action = getattr(self, "a_" + name)
            action.setProperty("glyph", glyph)
            action.setIcon(icon(glyph))
            hint = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            action.setToolTip(action.text().replace("…", "") + (f" ({hint})" if hint else ""))
        for action, text in ((self.a_rotate, tr("Ruota")), (self.a_delete, tr("Elimina")), (self.a_note, tr("Nota")),
                             (self.a_insert, tr("Inserisci PDF")), (self.a_extract, tr("Estrai")), (self.a_save, tr("Salva con nome"))):
            action.setIconText(text)

    def _build_menus(self) -> None:
        def menu(title, *groups, parent=None):
            result = (parent or self.menuBar()).addMenu(title)
            for i, group in enumerate(groups):
                if i:
                    result.addSeparator()
                result.addActions(group)
            return result

        file = menu(tr("File"), [self.a_open, self.a_create_images, self.a_close],
                    [self.a_save_current, self.a_save], [self.a_print, self.a_info], [self.a_exit])
        exports = QMenu(tr("Esporta"), file)
        exports.addActions([self.a_export_compressed, self.a_export_image, self.a_export_docx])
        file.insertMenu(self.a_print, exports)
        menu(tr("Modifica"), [self.a_undo, self.a_redo, self.a_copy],
             [self.a_edit_text, self.a_image, self.a_edit_image])
        view = menu(tr("Visualizza"), [self.a_prev, self.a_next],
                    [self.a_find, self.a_find_prev, self.a_find_next],
                    [self.a_sidebar, self.a_reunite_tabs, self.a_vector])
        zoom = QMenu(tr("Zoom"), view)
        zoom.addActions([self.a_zoom_in, self.a_zoom_out, self.a_fit_width, self.a_fit_page])
        view.insertMenu(self.a_prev, zoom)
        pages = menu(tr("Pagine"), [self.a_organize, self.a_blank, self.a_insert],
                     [self.a_extract, self.a_split], [self.a_number, self.a_bookmarks])
        menu(tr("Pagina corrente"), [self.a_rotate_ccw, self.a_rotate], [self.a_up, self.a_down],
             [self.a_delete], parent=pages)
        menu(tr("Annota"), [self.a_highlight, self.a_underline], [self.a_draw, self.a_note, self.a_stamp])
        menu(tr("Moduli"), [self.a_form], [self.a_prepare_form, self.a_detect_form])
        menu(tr("Strumenti"), [self.a_measure, self.a_ocr, self.a_export_compressed],
             [self.a_signature, self.a_watermark, self.a_attachments], [self.a_settings])
        menu(tr("Aiuto"), [self.a_updates], [self.a_about, self.a_licenses])

    def _build_toolbar(self) -> None:
        toolbar = QToolBar(tr("Documento"), self)
        toolbar.setObjectName("WorkspaceBar")
        self.tools_toolbar = toolbar
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        toolbar.setIconSize(QSize(20, 20))
        self.addToolBar(toolbar)
        toolbar.addAction(self.a_sidebar)
        toolbar.addAction(self.a_open)
        self.a_open.setIconText(tr("Apri"))
        save = QToolButton()
        save.setObjectName("PrimaryTool")
        save.setIconSize(toolbar.iconSize())
        save.setDefaultAction(self.a_save_current)
        save.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        save.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        save_menu = QMenu(save)
        save_menu.addAction(self.a_save)
        save.setMenu(save_menu)
        toolbar.addWidget(save)
        toolbar.addAction(self.a_print)
        toolbar.addSeparator()
        toolbar.addAction(self.a_undo)
        toolbar.addAction(self.a_redo)
        toolbar.addAction(self.a_edit_text)
        self.a_edit_text.setIconText(tr("Modifica testo"))
        self._label_buttons = [toolbar.widgetForAction(a) for a in (self.a_open, self.a_edit_text)]
        self._fit_toolbar()
        toolbar.addSeparator()
        self.annotate_button = grid_button(tr("Annota"), "highlight", [
            (tr("Testo"), [(self.a_copy, tr("Copia")), (self.a_highlight, tr("Evidenzia")),
                           (self.a_underline, tr("Sottolinea"))]),
            (tr("Annotazioni"), [(self.a_draw, tr("Disegna")), (self.a_note, tr("Nota")),
                                 (self.a_stamp, tr("Timbro"))]),
        ])
        self.pages_button = grid_button(tr("Pagine"), "organize", [
            (tr("Composizione"), [(self.a_organize, tr("Organizza")), (self.a_blank, tr("Pagina bianca")),
                                  (self.a_insert, tr("Inserisci PDF"))]),
            (tr("Pagina corrente"), [(self.a_rotate_ccw, tr("Ruota a sinistra")), (self.a_rotate, tr("Ruota a destra")),
                                     (self.a_delete, tr("Elimina")), (self.a_up, tr("Sposta su")),
                                     (self.a_down, tr("Sposta giù")), (self.a_extract, tr("Estrai"))]),
            (tr("Documento"), [(self.a_number, tr("Numera")), (self.a_bookmarks, tr("Segnalibri")),
                               (self.a_split, tr("Dividi PDF"))]),
        ])
        self.tools_button = grid_button(tr("Strumenti"), "tools", [
            (tr("Contenuto"), [(self.a_measure, tr("Misura")), (self.a_ocr, tr("OCR")), (self.a_image, tr("Inserisci immagine")),
                               (self.a_edit_image, tr("Modifica immagine"))]),
            (tr("Moduli e firma"), [(self.a_form, tr("Compila")), (self.a_prepare_form, tr("Prepara modulo")),
                                   (self.a_signature, tr("Firma"))]),
            (tr("Documento"), [(self.a_export_compressed, tr("Comprimi PDF")),
                               (self.a_watermark, tr("Filigrana")), (self.a_attachments, tr("Allegati"))]),
        ])
        self.annotate_control = toolbar.addWidget(self.annotate_button)
        self.pages_control = toolbar.addWidget(self.pages_button)
        self.tools_control = toolbar.addWidget(self.tools_button)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        self.document_state = QLabel()
        self.document_state.setObjectName("DocumentState")
        self.statusBar().addPermanentWidget(self.document_state)
        self.render_state = QLabel()
        self.render_state.setObjectName("DocumentState")
        self.render_state.setToolTip(tr("Resa della pagina corrente. Visualizza → Preferisci resa vettoriale per cambiare modalità."))
        self.statusBar().addPermanentWidget(self.render_state)

    def _fit_toolbar(self):
        style = (Qt.ToolButtonStyle.ToolButtonIconOnly if self.width() < 1024
                 else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        for button in self._label_buttons:
            button.setToolButtonStyle(style)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_label_buttons"):
            self._fit_toolbar()

    def _build_navigation(self):
        footer = QToolBar(tr("Pagine"), self)
        footer.setObjectName("NavigationBar")
        footer.setMovable(False)
        footer.setFloatable(False)
        footer.setAllowedAreas(Qt.ToolBarArea.BottomToolBarArea)
        self.navigation_toolbar = footer
        self.addToolBar(Qt.ToolBarArea.BottomToolBarArea, footer)
        leading_space = QWidget()
        leading_space.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        footer.addWidget(leading_space)
        navigation = QWidget()
        navigation.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.navigation = navigation
        row = QHBoxLayout(navigation)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        def button(action):
            widget = QToolButton()
            widget.setDefaultAction(action)
            widget.setIconSize(QSize(19, 19))
            row.addWidget(widget)
        button(self.a_prev)
        self.page_spin = PageNumberEdit()
        self.page_spin.page_requested.connect(self._page_spin_changed)
        self.page_spin.invalid_input.connect(lambda message: self.statusBar().showMessage(message, 7000))
        row.addWidget(self.page_spin)
        self.page_total = QLabel(" / 0  ")
        row.addWidget(self.page_total)
        button(self.a_next)
        row.addSpacing(8)
        button(self.a_zoom_out)
        self.zoom_combo = QComboBox()
        self.zoom_combo.setEditable(True)
        self.zoom_combo.addItems(["50%", "75%", "100%", "125%", "150%", "200%", "300%"])
        self.zoom_combo.setFixedWidth(76)
        self.zoom_combo.setToolTip(tr("Zoom (25–500%)"))
        self.zoom_combo.activated.connect(lambda _: self._zoom_selected())
        self.zoom_combo.lineEdit().returnPressed.connect(self._zoom_selected)
        row.addWidget(self.zoom_combo)
        button(self.a_zoom_in)
        fit = QToolButton()
        fit.setObjectName("ToolGroupButton")
        fit.setIconSize(QSize(19, 19))
        fit.setIcon(icon("width"))
        fit.setProperty("glyph", "width")
        fit.setToolTip(tr("Adatta larghezza o pagina"))
        fit.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(fit)
        menu.addActions([self.a_fit_width, self.a_fit_page])
        fit.setMenu(menu)
        row.addWidget(fit)
        self.navigation_control = footer.addWidget(navigation)
        trailing_space = QWidget()
        trailing_space.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        footer.addWidget(trailing_space)
        self.tools_toolbar.addAction(self.a_find)
        self.tools_toolbar.addAction(self.a_info)

    def _zoom_selected(self):
        if not self.current:
            return
        try:
            percent = int(self.zoom_combo.currentText().strip().rstrip("%"))
            if not 25 <= percent <= 500:
                raise ValueError
        except ValueError:
            self.statusBar().showMessage(tr("Indica uno zoom tra 25% e 500%"), 4000)
            self._update_zoom()
            return
        self.current.set_zoom(percent)

    def _update_zoom(self):
        if self.current:
            mode = self.current.viewer.zoomMode()
            suffix = tr(" · larghezza") if mode.name == "FitToWidth" else tr(" · pagina") if mode.name == "FitInView" else ""
            with QSignalBlocker(self.zoom_combo):
                self.zoom_combo.setCurrentText(f"{round(self.current.effective_zoom() * 100)}%")
            self.zoom_combo.setToolTip("Zoom" + suffix + " (25–500%)")

    def _build_searchbar(self) -> None:
        from .viewer.search_bar import SearchBar
        self.search_toolbar = SearchBar(self)
        self.search = self.search_toolbar.field
        self.search_status = self.search_toolbar.status
        self.search.textChanged.connect(self._search_changed)
        self._advanced_find = QShortcut(QKeySequence("Ctrl+Alt+F"), self)
        self._advanced_find.activated.connect(self._show_search_options)

    def _show_search_options(self):
        if self.current:
            self.focus_search()
            self.search_toolbar.options_menu()

    @property
    def current(self) -> DocumentTab | None:
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, DocumentTab) else None

    def show_settings(self):
        dialog = SettingsDialog(self.theme_name, self,
                                appearance_mode=self.appearance_mode,
                                language_name=saved_language(self.settings, self.language_name),
                                auto_updates=self.settings.value(AUTO_INSTALL_KEY, False, type=bool),
                                auto_updates_available=installation_scope() is not None)
        dialog.theme_applied.connect(self._apply_color_theme)
        dialog.language_applied.connect(self._apply_ui_language)
        dialog.auto_updates_applied.connect(self._apply_auto_updates)
        dialog.exec()
        dialog.deleteLater()

    def _apply_auto_updates(self, enabled):
        self.settings.setValue(AUTO_INSTALL_KEY, enabled)
        self.settings.sync()
        self.update_toast.set_install_allowed(self._auto_update_scope() is not None)
        if not enabled:
            self._cancel_update_install()

    def _auto_update_scope(self):
        return installation_scope() if self.settings.value(AUTO_INSTALL_KEY, False, type=bool) else None

    def _apply_ui_language(self, language):
        language = normalize_language(language)
        self.settings.setValue("ui/language", language)
        self.settings.sync()
        if language != self.language_name:
            self.statusBar().showMessage(tr("Lingua salvata. Riavvia il programma per applicarla."), 10000)

    def _apply_color_theme(self, name, mode):
        self.theme_name = normalize_theme(name)
        self.appearance_mode = normalize_mode(mode)
        self.settings.setValue("ui/theme", self.theme_name)
        self.settings.setValue("ui/appearance", self.appearance_mode)
        self.settings.sync()
        self._refresh_appearance()

    def _system_appearance_changed(self):
        if self.appearance_mode == "system":
            self._refresh_appearance()

    def _refresh_appearance(self):
        apply_theme(QApplication.instance(), self.theme_name, self.appearance_mode)
        # Custom drawings and vector icons share the same palette as Qt widgets.
        for window in QApplication.topLevelWidgets():
            if not isinstance(window, MainWindow):
                continue
            window.theme_name = self.theme_name
            window.appearance_mode = self.appearance_mode
            window.tabs.refresh_icons()
            for action in window.findChildren(QAction):
                if glyph := action.property("glyph"):
                    action.setIcon(icon(glyph))
            for button in window.findChildren(QPushButton) + window.findChildren(QToolButton):
                if glyph := button.property("glyph"):
                    color = theme_color("on_accent") if button.objectName() == "Primary" else None
                    button.setIcon(icon(glyph, color))
            for widget in window.findChildren(QWidget):
                widget.update()

    def _restore_window(self) -> None:
        geometry = self.settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)

    def _update_state(self, *_args) -> None:
        tab = self.current
        self.document_state.setVisible(tab is not None)
        self.render_state.setVisible(tab is not None)
        self._update_render_state()
        self.tools_toolbar.setVisible(tab is not None)
        self.search_toolbar.attach(tab)
        self.navigation_control.setVisible(tab is not None)
        self.navigation_toolbar.setVisible(tab is not None)
        self.annotate_control.setVisible(tab is not None)
        self.pages_control.setVisible(tab is not None)
        self.tools_control.setVisible(tab is not None)
        self.stack.setCurrentWidget(self.tabs if tab else self.welcome)
        for action in self._doc_actions:
            action.setEnabled(tab is not None)
        for action in self._edit_actions:
            action.setEnabled(tab is not None and not tab.editor.encrypted)
        self.a_form.setEnabled(tab is not None and bool(tab.form_fields))
        self.a_reunite_tabs.setEnabled(self.tabs.group_count() > 1)
        self.a_edit_text.setChecked(tab is not None and tab.inline_text.active)
        self.a_draw.setChecked(tab is not None and tab.ink.active)
        preparing = tab is not None and tab.form_designer.isVisible()
        self.a_measure.setEnabled(tab is not None and not preparing)
        self.a_measure.setChecked(tab is not None and tab.measurements.active)
        self.a_prepare_form.setEnabled(tab is not None and not tab.editor.encrypted)
        if preparing:
            for action in self._edit_actions:
                action.setEnabled(False)
            self.a_form.setEnabled(False)
        self.a_export_docx.setEnabled(tab is not None and not tab.editor.encrypted and self._export_job is None and not preparing)
        self.a_export_compressed.setEnabled(tab is not None and not tab.editor.encrypted and self._compression_job is None and not preparing)
        self.a_ocr.setEnabled(tab is not None and not tab.editor.encrypted and self._ocr_job is None and not preparing)
        self.search.setEnabled(tab is not None)
        self.page_spin.setEnabled(tab is not None)
        self.zoom_combo.setEnabled(tab is not None)
        self.a_copy.setEnabled(tab is not None and tab.viewer.has_selection)
        for action in (self.a_highlight, self.a_underline):
            action.setEnabled(tab is not None and not tab.editor.encrypted and tab.viewer.has_selection and not preparing)
        if tab:
            if tab.search_model.searchString() != tab._query:
                self._search_timer.start(180)
            self.a_undo.setEnabled((tab.editor.can_undo or bool(tab.ink.history) or tab.ink.current is not None or tab.signature.dirty) and not preparing)
            self.a_redo.setEnabled((tab.editor.can_redo or bool(tab.ink.future)) and not preparing)
            with QSignalBlocker(self.search):
                self.search.setText(tab._query)
            self._update_page(tab.page, tab.count)
            self._update_search_status()
            self._update_zoom()
            self.document_state.setText(tr("Sola lettura") if tab.editor.encrypted else tr("Modifiche da salvare") if tab.dirty else tr("Salvato"))
            self.setWindowTitle(f"{tab.title} — APE PDF Studio")
            self.statusBar().setToolTip(str(tab.editor.output_path))
            self.statusBar().showMessage(tr("Ctrl/⌘ + rotella: zoom · trascina con la rotella premuta: sposta · tasto destro: annota"))
        else:
            self.setWindowTitle("APE PDF Studio")
            self.document_state.clear()
            self._update_page(0, 0)
            with QSignalBlocker(self.search):
                self.search.clear()
            self.search_status.setText(tr("Scrivi per cercare"))
            self.a_find_next.setEnabled(False)
            self.a_find_prev.setEnabled(False)
            self.statusBar().showMessage(tr("Pronto — trascina un PDF qui oppure premi Ctrl+O"))

    def _refresh_titles(self) -> None:
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            self.tabs.setTabText(i, tab.title)
            self.tabs.setTabToolTip(i, str(tab.editor.output_path))
            if tab.editor.recovery_failed:
                self.statusBar().showMessage(tr("Recupero automatico non disponibile. Salva il documento."), 12000)
        self._update_state()

    def _update_page(self, page: int, count: int) -> None:
        reset = self._page_context is not self.current
        self._page_context = self.current
        self.page_spin.sync_page(max(1, page + 1), count, reset=reset)
        self.page_total.setText(f" / {count}   ")
        tab = self.current
        self.a_prev.setEnabled(tab is not None and page > 0)
        self.a_next.setEnabled(tab is not None and page < count - 1)
        editable = tab is not None and not tab.editor.encrypted and not tab.form_designer.isVisible()
        self.a_up.setEnabled(editable and page > 0)
        self.a_down.setEnabled(editable and page < count - 1)
        self.a_delete.setEnabled(editable and count > 1)
        self._update_render_state()

    def toggle_vector(self):
        if self.current:
            self.current.viewer.set_vector_enabled(self.a_vector.isChecked())
            self._update_render_state()

    def _update_render_state(self):
        tab = self.current
        if not tab:
            self.render_state.clear()
            return
        vectors = tab.viewer.vectors
        with QSignalBlocker(self.a_vector):
            self.a_vector.setChecked(vectors.enabled)
        if tab.ink.active:
            text = tr('Disegno')
        elif not vectors.enabled or tab.page in vectors.failed:
            text = tr("Compatibilità")
        elif tab.page in vectors.cache:
            text = tr("Vettoriale")
        else:
            text = tr("Preparazione vettoriale…")
        self.render_state.setText(text)

    def _search_tabs(self):
        tab = self.current
        if not tab:
            return []
        if tab.search_group is None:
            return [tab]
        opened = (self.tabs.widget(i) for i in range(self.tabs.count()))
        return [other for other in opened if other.search_group is tab.search_group]

    def _update_search_status(self):
        tab = self.current
        if not tab:
            return
        model = tab.search_model
        tabs = self._search_tabs()
        total = sum(t.search_model.count() for t in tabs)
        index = tab._selected_search+1
        if index:
            index += sum(t.search_model.count() for t in tabs[:tabs.index(tab)])
        states = {t.search_model.state for t in tabs}
        pending = model.query != tab._query
        if not tab._query:
            status = tr("Scrivi per cercare")
        elif pending:
            status = tr("Ricerca…")
        else:
            status = tr("{0} di {1}", index, total) if total else tr("Nessun risultato")
            if "running" in states:
                scanned = sum(t.search_model.scanned for t in tabs)
                pages = sum(len(t.search_model.pages) for t in tabs)
                status = (status+" · " if total else "") + tr("{0}/{1} pag.", scanned, pages)
            elif "error" in states:
                status = tr("Errore di ricerca")
            elif "partial" in states:
                status = tr("{0} risultati parziali", total)
            elif "cancelled" in states:
                status = tr("Ricerca interrotta")
        self.search_toolbar.ocr.setVisible(bool(model.empty_pages and not tab.editor.encrypted and
                                                tab._query and not pending and model.state == "done"))
        self.search_status.setText(status)
        self.search_status.setToolTip(status)
        self.search.setToolTip(status)
        self.search.setAccessibleDescription(status)
        self.a_find_next.setEnabled(total > 0 and not pending)
        self.a_find_prev.setEnabled(total > 0 and not pending)
        self.search_toolbar.reveal_match()

    def _page_spin_changed(self, value: int) -> None:
        if self.current:
            self.current.jump_to_page(value - 1)

    def _navigate(self, delta: int) -> None:
        if self.current:
            self.current.jump_to_page(self.current.page + delta)

    def _search_changed(self, query: str) -> None:
        if self.current:
            self.current._query = query.strip()
            self._cancel_search()
            if query.strip():
                self.current._search_open = True
                self.search_toolbar.show()
                self._search_timer.start(180)
                self._update_search_status()
            else:
                self._apply_search()

    def _cancel_search(self):
        for tab in self._search_tabs():
            tab.search_model.cancel()

    def _apply_search(self) -> None:
        self._search_timer.stop()
        tab = self.current
        if not tab:
            return
        previous = self._search_tabs()
        group = object() if tab.search_model.scope == "all" and tab._query else None
        members = [self.tabs.widget(i) for i in range(self.tabs.count())] if group else [tab]
        for other in previous:
            if other not in members:
                other.search_group = None
                other.search_model.scope = "document"
                other.search_model.discard_ocr()
                other._search_open = False
                other.set_search("")
        for member in members:
            member.search_group = group
            if member is not tab:
                member._search_open = True
                member.search_model.scope = "all"
                member.search_model.options = tab.search_model.options.copy()
                member.search_model.highlight_all = tab.search_model.highlight_all
            member.set_search(tab._query, activate=member is tab)

    def _search_step(self, delta: int) -> None:
        if not self.current:
            return
        if self._search_timer.isActive():
            self._apply_search()
            return
        tab = self.current
        tabs = self._search_tabs()
        target = tab._selected_search + delta
        if 0 <= target < tab.search_model.count():
            tab.select_result(target)
            return
        start = tabs.index(tab)
        for offset in range(1, len(tabs)+1):
            other = tabs[(start+delta*offset) % len(tabs)]
            if other.search_model.count():
                if other is not tab:
                    self.tabs.setCurrentIndex(self.tabs.indexOf(other))
                other.select_result(0 if delta > 0 else other.search_model.count()-1)
                return

    def focus_search(self) -> None:
        if self.current:
            self.current._search_open = True
            self.search_toolbar.attach(self.current)
            viewer = self.current.viewer
            if viewer.has_selection:
                self.search.setText(" ".join(viewer.selection.text().split())[:4096])
            self.search.setFocus()
            self.search.selectAll()

    def close_search(self):
        if self.current:
            self._search_timer.stop()
            self.search.clear()
            self.current.search_model.discard_ocr()
            self.current._search_open = False
            if self.current.sidebar.currentWidget() == self.current.results:
                self.current.sidebar.setCurrentWidget(self.current.thumbs)
            self.current.viewer.setFocus()
        self.search_toolbar.hide()

    def _highlight_search(self):
        tab = self.current
        if not tab or tab.editor.encrypted:
            return
        model = tab.search_model
        if model.state != "done" or tab._query != model.query:
            return
        groups = [(hit.page(), [r.getCoords() for r in hit.rectangles()])
                  for hit in model.results if hit.kind == "text" and hit.rectangles()]
        revision = model.revision
        if groups and self._confirm_pdf_content(tr("Evidenzia risultati"),
                tr("Aggiungere {0} evidenziazioni al PDF corrente? Puoi annullare con Ctrl+Z.", len(groups))):
            self._edit("highlight_search", groups, revision, tab=tab)

    def _extract_search(self):
        tab = self.current
        if tab and not tab.editor.encrypted and tab.search_model.state == "done" and tab._query == tab.search_model.query:
            pages = sorted(tab.search_model.by_page)
            if pages:
                self.extract_pages(tab=tab, suggested=",".join(str(p+1) for p in pages))

    def toggle_sidebar(self):
        if self.current:
            self.current.sidebar.setVisible(self.current.sidebar.isHidden())

    def thumbnail_menu(self, tab, position):
        if self.current is not tab:
            return
        item = tab.thumbs.itemAt(position)
        if item is None:
            return
        tab.jump_to_page(tab.thumbs.row(item))
        menu = QMenu(self)
        menu.addAction(self.a_organize)
        menu.addSeparator()
        menu.addActions([self.a_rotate, self.a_rotate_ccw])
        menu.addSeparator()
        menu.addActions([self.a_up, self.a_down, self.a_delete])
        menu.addSeparator()
        menu.addAction(self.a_blank)
        menu.addAction(self.a_extract)
        menu.addAction(self.a_export_image)
        menu.exec(tab.thumbs.viewport().mapToGlobal(position))
        menu.deleteLater()

    def markup(self, kind):
        tab = self.current
        if tab and tab.viewer.has_selection:
            self._edit("add_text_markup", tab.viewer.selection_page, tab.viewer.selection_rectangles(), kind)

    def open_dialog(self) -> None:
        start = str(self.settings.value("recent/directory", str(Path.home())))
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Apri documenti PDF"), start, tr("Documenti PDF (*.pdf)"))
        for path in paths:
            self.open_pdf(Path(path))

    def recover_documents(self):
        from datetime import datetime
        from ..core.broker_editor import BrokerEditor
        from ..core.documents.recovery import pending
        for copy in pending():
            timestamp = datetime.fromtimestamp(copy.path.stat().st_mtime).strftime("%x %X")
            buttons = QMessageBox.StandardButton
            answer = QMessageBox.question(self, tr("Recupero documenti"),
                tr("Modifiche non salvate del {0}. Salvare una copia? No elimina il recupero. Annulla lo conserva per 24 ore.", timestamp),
                buttons.Yes | buttons.No | buttons.Cancel, buttons.Cancel)
            if answer == buttons.No:
                copy.close(discard=True)
            elif answer == buttons.Yes:
                destination, _ = QFileDialog.getSaveFileName(self, tr("Salva copia recuperata"),
                    tr("Recuperato.pdf"), tr("Documenti PDF (*.pdf)"))
                if not destination:
                    continue
                path = self._pdf_output(destination)
                if path.exists() or path.resolve().is_relative_to(copy.folder.parent):
                    QMessageBox.warning(self, tr("Recupero documenti"), tr("Scegli un nuovo file per il recupero."))
                    continue
                def restore():
                    editor = BrokerEditor(copy.path)
                    try:
                        editor.save_as(path)
                    finally:
                        editor.close()
                if self._run(restore):
                    copy.close(discard=True)
                    self.open_pdf(path)

    def open_pdf(self, filename: Path) -> None:
        try:
            path = user_path(filename)
            for i in range(self.tabs.count()):
                candidate = self.tabs.widget(i)
                if same_file(candidate.editor.source, path) or same_file(candidate.editor.output_path, path):
                    self.tabs.setCurrentIndex(i)
                    return
            password = None
            while True:
                try:
                    tab = DocumentTab(path, self, password=password)
                    break
                except PDFPasswordRequired:
                    password, ok = QInputDialog.getText(
                        self, tr("Documento protetto"),
                        tr("Inserisci la password del documento PDF:"),
                        QLineEdit.EchoMode.Password,
                    )
                    if not ok:
                        return
        except Exception as exc:
            QMessageBox.critical(self, tr("Apertura PDF"), str(exc))
            return
        tab.editor.recovery_enabled = True
        tab.thumbs.customContextMenuRequested.connect(lambda pos, owner=tab: self.thumbnail_menu(owner, pos))
        tab.changed.connect(self._refresh_titles)
        tab.selection_changed.connect(lambda _, owner=tab: self._update_state() if self.current is owner else None)
        tab.markup_requested.connect(lambda kind, owner=tab: self.markup(kind) if self.current is owner else None)
        tab.viewer.note_requested.connect(lambda page, point, owner=tab: self.add_note_at(owner, page, point))
        tab.viewer.note_open_requested.connect(lambda page, index, owner=tab: self.open_note(owner, page, index))
        tab.viewer.note_move_requested.connect(lambda page, index, point, owner=tab:
            self._edit("move_note", page, index, (point.x(), point.y()), owner._load_path, tab=owner))
        tab.viewer.text_edit_requested.connect(lambda page, point, owner=tab: self.edit_text_at(owner, page, point))
        tab.viewer.link_requested.connect(lambda url, owner=tab: self.open_pdf_link(owner, url))
        tab.notice.form_requested.connect(lambda owner=tab: self.fill_form(owner))
        tab.notice.attachments_requested.connect(lambda owner=tab: self.manage_attachments(owner))
        tab.notice.links_requested.connect(lambda owner=tab: self.toggle_pdf_links(owner))
        tab.message.connect(lambda text, owner=tab: self.statusBar().showMessage(text, 5000) if self.current is owner else None)
        tab.viewer.zoomFactorChanged.connect(lambda _, owner=tab: self._update_zoom() if self.current is owner else None)
        tab.viewer.viewportResized.connect(lambda owner=tab: self._update_zoom() if self.current is owner else None)
        tab.viewer.vectors.changed.connect(lambda owner=tab: self._update_render_state() if self.current is owner else None)
        tab.page_changed.connect(lambda p, n, owner=tab: self._update_page(p, n) if self.current is owner else None)
        tab.search_changed.connect(lambda *_: self._update_search_status())
        tab.viewer.search_scroll.finished.connect(
            lambda owner=tab: self.search_toolbar.reveal_match() if self.current is owner else None)
        index = self.tabs.addTab(tab, icon("page"), tab.title)
        self.tabs.setTabToolTip(index, str(tab.editor.output_path))
        self.tabs.setCurrentIndex(index)
        self.settings.setValue("recent/directory", str(path.parent))
        self._remember_file(path)
        self._update_state()

    def _confirm_close(self, tab: DocumentTab, when_ready=None) -> bool:
        if not tab.form_designer.confirm_discard():
            return False
        if not tab.finish_form(when_ready):
            return False
        if not tab.editor.dirty:
            return True
        result = QMessageBox.question(
            self, tr("Modifiche non salvate"),
            tr("Salvare le modifiche a '{0}' prima di chiudere?", tab.editor.output_path.name),
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if result == QMessageBox.StandardButton.Save:
            return self._save_tab(tab)
        return result == QMessageBox.StandardButton.Discard

    def close_tab(self, index: int) -> None:
        tab = self.tabs.widget(index)
        if tab is not None and tab is self._ocr_tab:
            self.statusBar().showMessage(tr("Attendi l'OCR oppure premi Annulla nella finestra di avanzamento."))
            return
        if tab is None or not self._confirm_close(tab, lambda: self.close_tab(self.tabs.indexOf(tab))):
            return
        tab.close_document(defer_cleanup=True)
        self.tabs.removeTab(self.tabs.indexOf(tab))
        tab.deleteLater()
        self._update_state()

    def close_current(self) -> None:
        if self.tabs.currentIndex() >= 0:
            self.close_tab(self.tabs.currentIndex())

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._compression_job is not None:
            event.ignore()
            self.statusBar().showMessage(tr('Attendi la compressione PDF oppure premi Annulla nella finestra di avanzamento.'))
            return
        if self._ocr_job is not None:
            event.ignore()
            self.statusBar().showMessage(tr("Attendi l'OCR oppure premi Annulla nella finestra di avanzamento."))
            return
        if self._export_job is not None:
            event.ignore()
            self.statusBar().showMessage(tr("Attendi la conversione Word oppure premi Annulla nella finestra di avanzamento."))
            return
        # Finish every open draft before presenting any save/discard prompts.
        after_draft = self._close_for_update if self._install_on_close else self.close
        for index in range(self.tabs.count()):
            if not self.tabs.widget(index).inline_text.finish(after_draft):
                event.ignore()
                return
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            if not self._confirm_close(tab):
                if self._install_on_close:
                    self._cancel_update_install()
                event.ignore()
                return
        if self.close_guard is not None and not self.close_guard():
            event.ignore()
            return
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.sync()
        self._startup_timer.stop()
        self._startup_pending = False
        self.update_checker.cancel()
        self.update_toast.dismiss()
        for index in reversed(range(self.tabs.count())):
            tab = self.tabs.widget(index)
            tab.close_document(defer_cleanup=True)
            self.tabs.removeTab(index)
        if self._install_on_close:
            self._launch_update_installer()
        else:
            self._cancel_update_install()
        super().closeEvent(event)

    def _run(self, callable_, success=tr("Operazione completata"), *, output=None, notification=tr("Operazione completata")) -> bool:
        try:
            callable_()
        except PDFOperationError as exc:
            QMessageBox.warning(self, tr("Operazione PDF"), str(exc))
            return False
        except Exception as exc:
            QMessageBox.critical(self, tr("Errore imprevisto"), f"{type(exc).__name__}: {exc}")
            return False
        self._refresh_titles()
        self.statusBar().showMessage(success, 7000)
        if output is not None:
            self.toast.show_completion(notification, output)
        return True

    def _edit(self, method: str, *args, tab=None) -> None:
        tab = tab if tab is not None else self.current
        if tab is None or not tab.finish_form(lambda: self._edit(method, *args, tab=tab)):
            return
        self._run(lambda: tab.apply_edit(method, *args), tr("Modifica applicata · Usa Ctrl+Z per annullare"))

    def _confirm_pdf_content(self, title, text, *, warning=False):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setIcon(QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Question)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(text)
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.setEscapeButton(QMessageBox.StandardButton.No)
        result = dialog.exec()
        dialog.deleteLater()
        return result == QMessageBox.StandardButton.Yes

    def toggle_pdf_links(self, tab):
        if self.current is not tab:
            return False
        if tab.links_enabled:
            tab.links_enabled = False
        elif self._confirm_pdf_content(tr("Abilita collegamenti PDF"), tr(
                "Abilitare i collegamenti web e email per questo documento?\n\n"
                "L'abilitazione termina alla chiusura della scheda. Ogni apertura richiede la conferma dell'indirizzo. "
                "Il browser o il programma email possono comunicare con servizi esterni. "
                "Il PDF non può avviare programmi, aprire file locali o inviare automaticamente i dati del modulo.")):
            if self.current is not tab:
                return False
            tab.links_enabled = True
        tab.notice.links_enabled = tab.links_enabled
        tab.notice.refresh()
        return tab.links_enabled

    def open_pdf_link(self, tab, value):
        if self.current is not tab or not tab.finish_form():
            return
        url = allowed_url(value)
        if url is None or not any(entry["url"] == url for entries in tab.links.values() for entry in entries):
            return
        revision = tab.editor.path
        if not tab.links_enabled and not self.toggle_pdf_links(tab):
            return
        target = QUrl(url, QUrl.ParsingMode.StrictMode)
        if not target.isValid() or target.scheme() not in ("http", "https", "mailto"):
            return
        # Show the exact ASCII URL passed to the operating system, including
        # punycode hosts, path and query. PDF text never becomes rich text here.
        address = bytes(target.toEncoded()).decode("ascii")
        confirmed = self._confirm_pdf_content(tr("Apri collegamento PDF"),
            tr("Aprire questo indirizzo con il browser o il programma email?\n\n{0}\n\nDocumento: {1}",
               address, tab.editor.output_path.name))
        if confirmed and self.current is tab and tab.links_enabled and tab.editor.path == revision:
            if not QDesktopServices.openUrl(target):
                QMessageBox.warning(self, tr("Collegamento PDF"), tr("Impossibile aprire il collegamento con l'applicazione predefinita."))

    def fill_form(self, tab=None, name=None):
        # QAction.triggered supplies a boolean rather than a document.
        tab = self.current if tab is None or isinstance(tab, bool) else tab
        if tab is None or self.current is not tab or not tab.form_fields:
            return
        if not tab.inline_text.deactivate():
            return
        tab.inline_form.start(name)

    def prepare_form(self):
        if self.current and not self.current.editor.encrypted:
            self.current.form_designer.open()

    def detect_form(self):
        tab = self.current
        if not tab or not self.a_detect_form.isEnabled():
            return
        tab.form_designer.open()
        if tab.form_designer.isVisible():
            tab.form_designer.detect()

    def undo(self) -> None:
        if self.current:
            self._run(self.current.undo, tr("Modifica annullata"))

    def redo(self) -> None:
        if self.current:
            self._run(self.current.redo, tr("Modifica ripristinata"))

    def delete_page(self) -> None:
        tab = self.current
        if not tab:
            return
        confirmed = QMessageBox.question(
            self, tr("Elimina pagina"),
            tr('Eliminare la pagina {0} di {1}?\nPotrai annullare con Ctrl+Z.', tab.page + 1, tab.count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirmed == QMessageBox.StandardButton.Yes:
            self._edit("delete", tab.page)

    def _document_tool(self, method, args, *, tab=None):
        tab = tab if tab is not None else self.current
        if not tab or not tab.finish_form(lambda: self._document_tool(method, args, tab=tab)):
            return
        page = args[0] if method == 'insert_blank' else tab.page
        progress = EditProgress(tab.editor, method, args, self)
        try:
            progress.execute()
        finally:
            progress.deleteLater()
        tab._reload(page)
        tab.changed.emit()

    def page_tool(self, method, tab=None):
        from .dialogs.page_tools import BookmarkDialog, NumberDialog, Organizer, execute
        from .dialogs.picture_tools import PictureDialog, StampDialog, image_file
        tab = tab or self.current
        if (not tab or tab is not self.current or tab.editor.encrypted or tab.form_designer.isVisible()
                or not tab.finish_form(lambda: self.page_tool(method, tab))):
            return
        revision = tab.editor.path
        dialog = None
        try:
            if method == "organize":
                dialog = Organizer(tab, self)
                dialog.exec()
                return
            if method in ("image", "stamp"):
                if method == "image":
                    path = image_file(self)
                    if not path:
                        return
                    request = ("prepare_signature", path)
                else:
                    dialog = StampDialog(self)
                    if not dialog.exec():
                        return
                    request = dialog.arguments()
                if tab.inline_text.deactivate() and tab.ink.deactivate():
                    tab.signature.place(execute(self, tab.editor, *request), method)
                return
            if method == "edit_picture":
                bounds = execute(self, tab.editor, "pictures", tab.page)
                if not bounds:
                    QMessageBox.information(self, tr("Modifica immagine"),
                        tr("Nessuna immagine modificabile su questa pagina."))
                    return
                dialog = PictureDialog(tab, bounds, self)
            elif method == "update_bookmarks":
                dialog = BookmarkDialog(tab, self)
            else:
                dialog = NumberDialog(self)
            if dialog.exec():
                args = (*dialog.arguments(), revision)
                self._run(lambda: self._document_tool(method, args, tab=tab))
        except PDFOperationError as exc:
            QMessageBox.warning(self, tr("Modifica PDF"), str(exc))
        finally:
            if dialog is not None:
                dialog.deleteLater()

    def insert_blank(self):
        tab = self.current
        if not tab:
            return
        dialog = BlankPageDialog(tab.page, tab.count, self)
        if dialog.exec():
            self._run(lambda: self._document_tool('insert_blank', dialog.arguments()))
        dialog.deleteLater()

    def add_watermark(self):
        if not self.current:
            return
        dialog = WatermarkDialog(self)
        if dialog.exec():
            self._run(lambda: self._document_tool('add_watermark', dialog.arguments()))
        dialog.deleteLater()

    def manage_attachments(self, tab=None):
        tab = tab or self.current
        if not tab or tab is not self.current or tab.editor.encrypted or not self.a_attachments.isEnabled():
            return
        if not tab.finish_form(lambda: self.manage_attachments(tab)):
            return
        dialog = AttachmentsDialog(tab, self)
        try:
            dialog.refresh()
            dialog.exec()
        except PDFOperationError as exc:
            QMessageBox.warning(self, tr("Allegati PDF"), str(exc))
        finally:
            dialog.deleteLater()

    def insert_pdf(self) -> None:
        tab = self.current
        if not tab:
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Inserisci PDF dopo la pagina corrente"), "", tr("Documenti PDF (*.pdf)"))
        if path:
            self._edit("insert_pdf", path, tab.page)

    def add_note(self) -> None:
        tab = self.current
        if tab and not tab.signature.finish():
            return
        if tab and tab.ink.active and not tab.ink.deactivate():
            return
        if not tab:
            return
        tab.viewer.begin_placement("note")

    @staticmethod
    def _position_note_dialog(dialog, tab, page, point):
        dialog.adjustSize()
        position = tab.viewer.page_transform(page).map(point).toPoint()
        position = tab.viewer.viewport().mapToGlobal(position)
        screen = tab.viewer.screen().availableGeometry()
        dialog.move(max(screen.left(), min(position.x() + 24, screen.right() - dialog.width())),
                    max(screen.top(), min(position.y(), screen.bottom() - dialog.height())))

    def add_note_at(self, tab, page, point):
        if tab.editor.encrypted:
            return
        dialog = NoteDialog(save=lambda text: tab.apply_edit("add_note", page, text, (point.x(), point.y())), parent=self)
        self._position_note_dialog(dialog, tab, page, point)
        dialog.exec()
        dialog.deleteLater()

    def open_note(self, tab, page, index):
        entry = next((n for n in tab.viewer.notes.get(page, []) if n["index"] == index), None)
        if entry is None:
            return
        editable = not tab.editor.encrypted
        dialog = NoteDialog(entry["text"],
                            save=(lambda text: tab.apply_edit("update_note", page, index, text)) if editable else None,
                            delete=(lambda: tab.apply_edit("update_note", page, index, None)) if editable else None, parent=self)
        from PySide6.QtCore import QPointF
        self._position_note_dialog(dialog, tab, page, QPointF(entry["rect"][2], entry["rect"][1]))
        dialog.exec()
        dialog.deleteLater()

    def edit_text_at(self, tab, page, point):
        if tab.editor.encrypted:
            return
        tab.inline_text.start(page, point)

    @staticmethod
    def _choose_output_name(source: Path, suffix: str) -> str:
        return str(source.with_name(source.stem + suffix + ".pdf"))

    def _confirm_overwrite(self, path: Path) -> bool:
        if not path.exists():
            return True
        answer = QMessageBox.warning(
            self, tr("Sovrascrittura file"),
            tr('Il file esiste già:\n{0}\n\nSostituirlo definitivamente?', path),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _output_available(self, path: Path, tab: DocumentTab) -> bool:
        for index in range(self.tabs.count()):
            other = self.tabs.widget(index)
            if other is not tab and any(same_file(path, target) for target in (other.editor.source, other.editor.output_path)):
                QMessageBox.warning(self, tr("Documento aperto"), tr("Il file è aperto in un'altra scheda. Scegli un altro nome."))
                return False
        return True

    @staticmethod
    def _pdf_output(destination: str) -> Path:
        path = Path(destination).expanduser()
        if not path.suffix:
            path = path.with_suffix(".pdf")
        return user_path(path)

    def save(self) -> None:
        if self.current:
            self._save_tab(self.current)

    def _save_tab(self, tab: DocumentTab) -> bool:
        if tab.editor.encrypted or not tab.finish_form(lambda: self._save_tab(tab)):
            return False
        if tab.editor.output_path == tab.editor.source:
            return self._save_as_tab(tab)
        path = tab.editor.output_path
        if not self._output_available(path, tab):
            return False
        return self._run(lambda: tab.editor.save_as(path), tr('PDF salvato: {0}', path.name),
                         output=path, notification=tr("PDF salvato"))

    def print_document(self, *, tab=None) -> None:
        tab = tab if tab is not None else self.current
        if tab and tab.finish_form(lambda: self.print_document(tab=tab)):
            def show_print():
                dialog = PrintDialog(tab, self)
                try:
                    dialog.exec()
                finally:
                    dialog.done(dialog.result())
                    dialog.deleteLater()
            self._run(show_print, tr("Pronto"))

    def save_as(self) -> None:
        if self.current:
            self._save_as_tab(self.current, offer_repair=True)

    def _choose_metadata_repair(self, info) -> bool | None:
        warnings = []
        if info.signatures:
            warnings.append(tr("La riparazione può invalidare le firme digitali nella copia."))
        if info.pdfa:
            warnings.append(tr("La riparazione può invalidare la conformità PDF/A della copia."))
        dialog = QMessageBox(self)
        dialog.setWindowTitle(tr("Lettura metadati incompleta"))
        dialog.setIcon(QMessageBox.Icon.Warning if warnings else QMessageBox.Icon.Question)
        dialog.setText(tr("Rimuovere i riferimenti XMP difettosi dalla copia?"))
        dialog.setInformativeText("\n".join(warnings))
        standard = dialog.addButton(tr("Salva con nome"), QMessageBox.ButtonRole.AcceptRole)
        repaired = dialog.addButton(tr("Salva una copia riparata"), QMessageBox.ButtonRole.ActionRole)
        cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
        cancel.setText(tr("Annulla"))
        dialog.setDefaultButton(standard)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        selected = dialog.clickedButton()
        dialog.deleteLater()
        if selected not in (standard, repaired):
            return None
        return selected == repaired

    def _save_as_tab(self, tab: DocumentTab, *, offer_repair=False) -> bool:
        if not tab.finish_form(lambda: self._save_as_tab(tab, offer_repair=offer_repair)):
            return False
        repair = False
        editor = tab.editor
        if offer_repair and not editor.encrypted and "invalid_metadata" in editor.security_report.findings:
            repair = self._choose_metadata_repair(editor.document_info)
            if repair is None:
                return False
        proposed = self._choose_output_name(editor.output_path, "_repaired" if repair else "_edited")
        title = tr("Salva una copia riparata") if repair else tr("Salva PDF con nome")
        destination, _ = QFileDialog.getSaveFileName(self, title, proposed, tr("Documenti PDF (*.pdf)"), options=QFileDialog.Option.DontConfirmOverwrite)
        if not destination:
            return False
        path = self._pdf_output(destination)
        if repair and any(same_file(path, target) for target in (editor.source, editor.output_path)):
            QMessageBox.warning(self, tr("Operazione PDF"), tr("Scegli un altro nome per la copia riparata."))
            return False
        if not self._output_available(path, tab) or not self._confirm_overwrite(path):
            return False
        save = editor.save_repaired_metadata_copy if repair else editor.save_as
        success = self._run(lambda: save(path), tr('PDF salvato in {0}', path),
                            output=path, notification=tr("Copia riparata salvata") if repair else tr("PDF salvato"))
        if success:
            self._remember_file(path)
        return success

    def extract_pages(self, *, tab=None, suggested=None) -> None:
        tab = tab if tab is not None else self.current
        if not tab or not tab.finish_form(lambda: self.extract_pages(tab=tab, suggested=suggested)):
            return
        spec, ok = QInputDialog.getText(
            self, tr("Estrai pagine"), tr('Pagine disponibili: 1–{0}. Inserisci, ad esempio, 1,3-5:', tab.count),
            text=suggested or str(tab.page + 1)
        )
        if not ok:
            return
        try:
            pages = parse_page_range(spec, tab.count)
        except PDFOperationError as exc:
            QMessageBox.warning(self, tr("Pagine non valide"), str(exc))
            return
        proposed = self._choose_output_name(tab.editor.output_path, "_pages")
        destination, _ = QFileDialog.getSaveFileName(self, tr("Salva pagine estratte"), proposed, tr("Documenti PDF (*.pdf)"), options=QFileDialog.Option.DontConfirmOverwrite)
        if destination:
            path = self._pdf_output(destination)
            if self._output_available(path, tab) and self._confirm_overwrite(path):
                self._run(lambda: tab.editor.extract(pages, path), tr('Pagine estratte in {0}', path),
                          output=path, notification=tr("Pagine PDF esportate"))

    def split_pdf(self, *, tab=None) -> None:
        tab = tab if tab is not None else self.current
        if not tab or tab.editor.encrypted or not tab.finish_form(lambda: self.split_pdf(tab=tab)):
            return
        if tab.count < 2:
            QMessageBox.information(self, tr("Dividi PDF"), tr("Servono almeno due pagine per dividere il PDF."))
            return
        dialog = SplitDialog(tab.editor, tab.count, self)
        try:
            if dialog.exec() and dialog.outputs:
                folder = dialog.outputs[0].parent
                self.statusBar().showMessage(tr("Creati {0} PDF in {1}", len(dialog.outputs), folder), 7000)
                self.toast.show_completion(tr("PDF diviso"), folder,
                                           tr("{0} file PDF creati", len(dialog.outputs)))
        finally:
            dialog.deleteLater()

    def export_image(self, *, tab=None) -> None:
        tab = tab if tab is not None else self.current
        if tab and not tab.finish_form(lambda: self.export_image(tab=tab)):
            return
        if not tab or tab.editor.encrypted:
            return
        page = tab.page
        resolution, accepted = QInputDialog.getItem(
            self, tr("Esporta pagina come immagine"), tr('Pagina {0} · Risoluzione:', page + 1),
            [tr("150 dpi — schermo"), tr("300 dpi — stampa"), tr("600 dpi — alta qualità"), tr("72 dpi — file leggero")], 0, False)
        if not accepted:
            return
        dpi = int(resolution.split()[0])
        proposed = str(tab.editor.output_path.with_name(f"{tab.editor.output_path.stem}_pagina_{page + 1}.png"))
        destination, selected_filter = QFileDialog.getSaveFileName(
            self, tr("Salva pagina come immagine"), proposed, tr("Immagine PNG (*.png);;Immagine JPEG (*.jpg *.jpeg)"),
            options=QFileDialog.Option.DontConfirmOverwrite)
        if not destination:
            return
        path = Path(destination).expanduser()
        if not path.suffix:
            path = path.with_suffix(".jpg" if "JPEG" in selected_filter else ".png")
        path = user_path(path)
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            QMessageBox.warning(self, tr("Formato immagine"), tr("Usa l'estensione .png, .jpg oppure .jpeg."))
            return
        if self._output_available(path, tab) and self._confirm_overwrite(path):
            self._run(lambda: export_page_image(tab.pdf, page, path, dpi), tr('Pagina {0} esportata in {1}', page + 1, path),
                      output=path, notification=tr("Immagine esportata"))

    def export_compressed(self, *, tab=None) -> None:
        tab = tab if tab is not None else self.current
        if (not tab or tab.editor.encrypted or self._compression_job is not None
                or not tab.finish_form(lambda: self.export_compressed(tab=tab))):
            return
        dialog = CompressionDialog(self)
        try:
            if not dialog.exec():
                return
            level = dialog.slider.value()
        finally:
            dialog.deleteLater()
        destination, _ = QFileDialog.getSaveFileName(
            self, tr('Esporta PDF compresso'), self._choose_output_name(tab.editor.output_path, '_compressed'),
            tr('Documenti PDF (*.pdf)'), options=QFileDialog.Option.DontConfirmOverwrite)
        if not destination:
            return
        path = self._pdf_output(destination)
        if any(same_file(path, original) for original in (tab.editor.source, tab.editor.output_path)):
            QMessageBox.warning(self, tr('Esporta PDF compresso'), tr('La compressione richiede una nuova copia PDF.'))
            return
        if not self._output_available(path, tab) or not self._confirm_overwrite(path):
            return
        try:
            job = CompressedPdfExportJob(tab.editor.path, path, level, self, zone=tab.editor._zone,
                                         protected_paths=(tab.editor.source, tab.editor.output_path))
        except (OSError, PDFOperationError) as exc:
            QMessageBox.warning(self, tr('Esporta PDF compresso'), str(exc))
            return
        self._compression_job = job
        progress = QProgressDialog(tr('Preparazione della copia compressa…'), tr('Annulla'), 0, 4, self)
        progress.setWindowTitle(tr('Esporta PDF compresso'))
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumWidth(460)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        progress.canceled.connect(job.cancel)
        job.progress.connect(lambda done, total, label: (progress.setMaximum(total + 1),
                                                        progress.setValue(done), progress.setLabelText(label)))
        job.succeeded.connect(self._pdf_compressed)
        job.failed.connect(lambda message: QMessageBox.warning(self, tr('Esporta PDF compresso'), message))
        job.cancelled.connect(lambda: self.statusBar().showMessage(tr('Compressione PDF annullata'), 7000))
        def finish():
            progress.close()
            progress.deleteLater()
            self._compression_job = None
            self._update_state()
            job.deleteLater()
        job.finished.connect(finish)
        self._update_state()
        job.start()

    def _pdf_compressed(self, path, result):
        before, after = result['before'], result['after']
        saved = (before - after) * 100 / before
        detail = tr('{0} → {1} · risparmio {2}%', self._file_size(before), self._file_size(after), f'{saved:.1f}')
        if before == after:
            detail += tr(' · PDF già ottimizzato: dimensione invariata.')
        self.statusBar().showMessage(detail, 10000)
        self.toast.show_completion(tr('PDF compresso esportato'), path, detail)

    @staticmethod
    def _file_size(size):
        return f'{size / (1024 * 1024):.2f} MiB' if size >= 1024 * 1024 else f'{size / 1024:.1f} KiB'

    def export_docx(self, *, tab=None) -> None:
        tab = tab if tab is not None else self.current
        if tab and not tab.finish_form(lambda: self.export_docx(tab=tab)):
            return
        if not tab or tab.editor.encrypted or self._export_job is not None:
            return
        proposed = str(tab.editor.output_path.with_suffix(".docx"))
        destination, _ = QFileDialog.getSaveFileName(
            self, tr("Esporta tutto il PDF in Word"), proposed, tr("Documento Word (*.docx)"),
            options=QFileDialog.Option.DontConfirmOverwrite)
        if not destination:
            return
        path = Path(destination).expanduser()
        if not path.suffix:
            path = path.with_suffix(".docx")
        path = user_path(path)
        if path.suffix.lower() != ".docx":
            QMessageBox.warning(self, tr("Formato Word"), tr("Usa l'estensione .docx."))
            return
        if not self._output_available(path, tab) or not self._confirm_overwrite(path):
            return
        try:
            job = DocxExportJob(tab.editor.path, path, self, zone=tab.editor._zone)
        except OSError as exc:
            QMessageBox.warning(self, tr("Esportazione Word"), tr('Impossibile preparare il PDF: {0}', exc))
            return
        self._export_job = job
        progress = QProgressDialog(
            tr("Conversione locale. Il testo sarà modificabile; le scansioni saranno incluse come immagini.\n"
            "L'impaginazione può differire dal PDF."), tr("Annulla"), 0, tab.count + 1, self)
        progress.setWindowTitle(tr("Esportazione Word"))
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumWidth(460)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        progress.canceled.connect(job.cancel)
        job.progress.connect(lambda done, total, label: (
            progress.setMaximum(total + 1), progress.setValue(done),
            progress.setLabelText(label + tr("\nTesto modificabile · scansioni come immagini\nImpaginazione da controllare"))))
        job.succeeded.connect(self._docx_exported)
        job.failed.connect(lambda message: QMessageBox.warning(self, tr("Esportazione Word"), message))
        job.cancelled.connect(lambda: self.statusBar().showMessage(tr("Esportazione Word annullata"), 7000))
        def finish():
            progress.close()
            progress.deleteLater()
            self._export_job = None
            self._update_state()
            job.deleteLater()
        job.finished.connect(finish)
        self._update_state()
        job.start()

    def _docx_exported(self, path, result):
        count = len(result.get("image_pages", []))
        detail = (tr("{0} pagine esportate · Controlla l'impaginazione in Word.", result['pages'])
                  + (tr(' {0} pagine senza testo incluse come immagini; OCR non eseguito.', count) if count else ""))
        self.toast.show_completion(tr("Documento Word esportato"), path, detail)

    def recognize_text(self, *, tab=None, temporary=False):
        tab = tab if tab is not None else self.current
        if tab and not tab.finish_form(lambda: self.recognize_text(tab=tab, temporary=temporary)):
            return
        if not tab or tab.editor.encrypted or self._ocr_job is not None:
            return
        dialog = OcrDialog(tab.page, tab.count, self)
        if temporary:
            dialog.setWindowTitle(tr("OCR temporaneo per la ricerca…"))
            dialog.scope.setCurrentIndex(dialog.scope.findData("range"))
            dialog.range.setText(",".join(str(p+1) for p in sorted(tab.search_model.empty_pages)))
        try:
            if not dialog.exec():
                return
            job = OcrJob(tab.editor.path, language=dialog.language.currentData(), pages=dialog.pages,
                         dpi=dialog.dpi.currentData(), download=dialog.download.isChecked(), parent=self)
        except (OSError, PDFOperationError) as exc:
            QMessageBox.warning(self, tr("Riconoscimento OCR"), str(exc))
            return
        finally:
            dialog.deleteLater()
        self._ocr_job, self._ocr_tab = job, tab
        progress = QProgressDialog(tr("Preparazione OCR locale…"), tr("Annulla"), 0, tab.count + 1, self)
        progress.setWindowTitle(tr("Riconoscimento OCR"))
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumWidth(470)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        progress.canceled.connect(job.cancel)
        job.progress.connect(lambda done, total, label: (
            progress.setMaximum(total + 1), progress.setValue(done), progress.setLabelText(label)))
        completed = self._search_ocr_completed if temporary else self._ocr_completed
        job.succeeded.connect(lambda path, result: completed(tab, job.revision, path, result))
        job.failed.connect(lambda message: QMessageBox.warning(self, tr("Riconoscimento OCR"), message))
        job.cancelled.connect(lambda: self.statusBar().showMessage(tr("OCR annullato. Il documento non è stato modificato."), 7000))

        def finish():
            progress.close()
            progress.deleteLater()
            self._ocr_job = self._ocr_tab = None
            self._update_state()
            job.deleteLater()

        job.finished.connect(finish)
        self._update_state()
        job.start()

    def _search_ocr_completed(self, tab, revision, path, result):
        if not result.get("recognized"):
            self.statusBar().showMessage(tr("Nessun testo riconosciuto."), 7000)
            return

        def use_copy():
            model = tab.search_model
            copy = tab.editor.search_ocr_copy(path, revision)
            model.discard_ocr()
            model.ocr_source = copy
            tab.set_search(tab._query)

        self._run(use_copy, tr("OCR temporaneo attivo. Il PDF non è stato modificato."))

    def _ocr_completed(self, tab, revision, path, result):
        recognized = len(result.get("recognized", []))
        if recognized:
            if not self._run(lambda: tab.apply_edit("apply_ocr", path, revision), tr("OCR completato · Modifiche da salvare")):
                return
        detail = (tr('{0} pagine riconosciute; {1} già con testo; {2} senza testo riconosciuto.', recognized, len(result.get('skipped', [])), len(result.get('empty', []))))
        if result.get("reduced_dpi"):
            detail += tr(" Risoluzione ridotta per le pagine di grandi dimensioni.")
        if recognized:
            detail += tr(" Controlla il testo. Usa Salva per conservarlo oppure Ctrl+Z per annullare.")
        QMessageBox.information(self, tr("OCR completato"), detail)

    def schedule_update_check(self) -> None:
        """Called once by the entrypoint after showing the application window."""
        if not self._startup_requested:
            self._startup_requested = True
            self._startup_timer.start(800)

    def _check_startup_update(self):
        self._startup_pending = True
        if self.update_checker.checked:
            if self.update_checker.error:
                self._startup_update_failed(self.update_checker.error)
            else:
                self._startup_update_finished(self.update_checker.release)
        else:
            self.update_checker.check()

    def _startup_update_finished(self, release):
        if self._startup_pending:
            self._startup_pending = False
            self.update_toast.show_update(release, allow_install=self._auto_update_scope() is not None)

    def _startup_update_failed(self, _message):
        self._startup_pending = False

    def show_updates(self) -> None:
        dialog = UpdatesDialog(self, checker=self.update_checker, allow_install=self._auto_update_scope() is not None)
        dialog.check()
        dialog.exec()
        release = dialog.install_release
        dialog.deleteLater()
        if release is not None:
            self._start_update_install(release)

    def _start_update_install(self, release):
        scope = self._auto_update_scope()
        if scope is None or release is None or not release.update_available or release.installer is None:
            return
        if self._update_install_job is not None:
            if self._update_install_job.prepared and self._update_install_job.release == release:
                self._confirm_update_install()
                return
            if not self._update_install_job.prepared:
                self._update_progress.raise_()
                return
            self._cancel_update_install()
        self.update_toast.dismiss()
        job = self._update_install_job = UpdateInstaller(release, scope, self)
        progress = self._update_progress = QProgressDialog("", tr("Annulla"), 0, release.installer.size, self)
        progress.setWindowTitle(tr("Aggiornamenti"))
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        progress.canceled.connect(self._cancel_update_install)
        job.progress.connect(progress.setValue)
        job.status.connect(progress.setLabelText)
        job.ready.connect(self._confirm_update_install)
        job.failed.connect(self._update_install_failed)
        progress.show()
        job.start()

    def _confirm_update_install(self):
        self._update_progress.hide()
        result = QMessageBox.question(self, tr("Aggiornamenti"),
            tr("Installare APE PDF Studio {0}? L’app ti chiederà di salvare le modifiche prima di chiudersi e avviare il setup.",
                self._update_install_job.release.version),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if result == QMessageBox.StandardButton.Yes:
            self._close_for_update()
        else:
            self._cancel_update_install()

    def _close_for_update(self):
        if self._update_install_job is None:
            return
        if self._auto_update_scope() != self._update_install_job.scope:
            self._cancel_update_install()
            return
        self._install_on_close = True
        try:
            self.close()
        finally:
            self._install_on_close = False

    def _update_install_failed(self, message):
        self._cancel_update_install()
        QMessageBox.warning(self, tr("Aggiornamenti"), message + "\n\n" +
            tr("Puoi aprire la release su GitHub dalla finestra Aggiornamenti."))

    def _cancel_update_install(self):
        self._dispose_update_install(launch=False)

    def _launch_update_installer(self):
        if not self._dispose_update_install(launch=True):
            QMessageBox.warning(self, tr("Aggiornamenti"), tr("Impossibile avviare l’installer dell’aggiornamento."))

    def _dispose_update_install(self, *, launch):
        progress, self._update_progress = self._update_progress, None
        if progress is not None:
            progress.hide()
            progress.deleteLater()
        job, self._update_install_job = self._update_install_job, None
        if job is None:
            return False
        result = launch and job.launch()
        if not result:
            job.cancel()
        job.deleteLater()
        return result

    def about(self) -> None:
        QMessageBox.information(
            self, tr("Informazioni su APE PDF Studio"),
            tr("APE PDF Studio {0}\n\n"
            "Rendering: tracciati MuPDF / Qt SVG; compatibilità QtPdf (PDFium)\nEditing: pypdf\nInterfaccia: PySide6\n\n"
            "Operazioni non distruttive, cronologia Undo/Redo e salvataggio esplicito.\n"
            "Le firme digitali non vengono preservate dalle modifiche ai PDF.", __version__)
            + "\n\n" + tr("Autore: {0}", __author__)
            + "\n" + f"Copyright (C) 2027 {__author__}"
            + "\n\n" + tr("Licenza: GNU AGPLv3. Questo programma è distribuito senza garanzie.")
            + "\n" + "Qt/PySide6: LGPLv3 / GPL · PyMuPDF/MuPDF: AGPLv3"
            + "\n" + tr("Testi delle licenze e istruzioni per i sorgenti: Aiuto → Licenze e codice sorgente.")
            + "\n\n" + tr('Garanzie e responsabilità') + "\n" + software_disclaimer()
        )

    def show_licenses(self) -> None:
        LicensesDialog(self).exec()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and any(
            url.isLocalFile() and url.toLocalFile().lower().endswith(".pdf")
            for url in event.mimeData().urls()
        ):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile() and url.toLocalFile().lower().endswith(".pdf"):
                self.open_pdf(Path(url.toLocalFile()))
        event.acceptProposedAction()
