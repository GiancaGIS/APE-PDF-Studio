"""Exercise the actual toolbar popups, shared actions and compact layout."""
import pytest
from PySide6.QtCore import QFile, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from test_gui import app, text_pdf, window, wait_for
from test_localization import preferences
from ape_pdf_studio.ui.icons import _GLYPHS, icon
from ape_pdf_studio.ui.main_window import MainWindow
from ape_pdf_studio.ui.theme import apply_theme


def test_vector_icons_follow_theme_and_scale(app):
    def pixels(glyph, mode=QIcon.Mode.Normal):
        image = glyph.pixmap(QSize(20, 20), 2.0, mode).toImage()
        assert image.width() == image.height() == 40
        return {image.pixelColor(x, y).name() for x in range(40) for y in range(40)
                if image.pixelColor(x, y).alpha() > 200}

    colors = []
    try:
        for appearance in ("light", "dark"):
            apply_theme(app, "blue", appearance)
            assert QFile.exists("apeicons:chevron-down.svg")
            for name in _GLYPHS:
                assert pixels(icon(name)), name
            colors.append(pixels(icon("draw")))
            assert colors[-1] != pixels(icon("draw"), QIcon.Mode.Disabled)
            assert pixels(icon("open")) != pixels(icon("draw"))
            assert "#172b45" in pixels(icon("down", "#172b45"))
        assert colors[0] != colors[1]
    finally:
        apply_theme(app)


def test_welcome_shortcuts(app, preferences, monkeypatch):
    calls = []
    monkeypatch.setattr("ape_pdf_studio.ui.dialogs.picture_tools.create_pdf", lambda parent: calls.append("images"))
    monkeypatch.setattr(MainWindow, "open_dialog", lambda self: calls.append("open"))
    widget = MainWindow()
    try:
        widget.show()
        QTest.qWait(30)
        button = next(b for b in widget.welcome.findChildren(QPushButton) if b.property("glyph") == "image")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        QTest.keyClick(widget, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
        assert calls == ["images", "open"]
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_menu_groups_and_shortcuts(window):
    menus = [a.menu() for a in window.menuBar().actions()]
    assert [m.title() for m in menus] == [
        "File", "Modifica", "Visualizza", "Pagine", "Annota", "Moduli", "Strumenti", "Aiuto"]
    assert all(sum(not a.isSeparator() for a in m.actions()) <= 10 for m in menus)
    def entries(menu):
        for action in menu.actions():
            if action.menu():
                yield from entries(action.menu())
            elif not action.isSeparator():
                yield action
    actions = {action for menu in menus for action in entries(menu)}
    assert set(window._doc_actions + window._edit_actions) <= actions
    assert window.a_settings in menus[6].actions()
    assert window.a_prepare_form in menus[5].actions()
    assert window.a_bookmarks in menus[3].actions()
    QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert window.search_toolbar.isVisible()


def test_real_popup_shares_state_and_closes_before_trigger(window):
    button = window.annotate_button
    menu = button.menu()
    tile = menu.tiles[window.a_draw]
    assert window.a_draw not in window.tools_toolbar.actions()
    assert window.a_draw in window.menuBar().actions()[4].menu().actions()
    assert not menu.tiles[window.a_copy].isEnabled()
    calls = []
    window.a_draw.triggered.connect(lambda: calls.append(menu.isVisible()))
    QTimer.singleShot(100, lambda: QTest.mouseClick(tile, Qt.MouseButton.LeftButton))
    QTimer.singleShot(1500, menu.close)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    wait_for(lambda: bool(calls))
    assert calls == [False]
    assert window.current.ink.active and tile.isChecked()
    window.a_draw.trigger()
    assert not tile.isChecked()


def test_keyboard_grid_navigation_and_activation(window):
    menu = window.pages_button.menu()
    menu.popup(window.pages_button.mapToGlobal(QPoint(0, 0)))
    wait_for(menu.isVisible)
    first = menu.tiles[window.a_organize]
    first.setFocus()
    QTest.keyClick(first, Qt.Key.Key_Down)
    target = menu.tiles[window.a_rotate_ccw]
    assert menu.focusWidget() is target
    QTest.keyClick(target, Qt.Key.Key_Return)
    assert not menu.isVisible()
    assert window.current.editor.dirty
    menu.popup(QPoint(20, 20))
    QTest.keyClick(menu, Qt.Key.Key_Escape)
    assert not menu.isVisible()


def test_detect_from_forms_menu_opens_review_on_current_page(window, monkeypatch):
    tab = window.current
    panel = tab.form_designer
    tab.jump_to_page(1)
    calls = []
    monkeypatch.setattr(panel, "detect", lambda: calls.append(panel.pages.text()))
    window.a_detect_form.trigger()
    assert calls == ["2"] and panel.isVisible() and not tab.editor.dirty
    assert not window.a_detect_form.isEnabled()
    assert not window.pages_button.menu().tiles[window.a_organize].isEnabled()
    assert not window.pages_button.menu().tiles[window.a_delete].isEnabled()
    panel.close_preparation()
    assert window.pages_button.menu().tiles[window.a_delete].isEnabled()


@pytest.mark.parametrize("language", ["it", "en", "es", "fr"])
def test_compact_toolbar_and_grid_labels(app, preferences, text_pdf, language):
    preferences.setValue("ui/language", language)
    preferences.sync()
    widget = MainWindow()
    try:
        widget.resize(900, 620)
        widget.show()
        assert not widget.tools_toolbar.isVisible()
        assert not widget.tools_button.isVisible()
        widget.open_pdf(text_pdf)
        QTest.qWait(70)
        for action in (widget.a_info, widget.a_find, widget.a_open, widget.a_edit_text):
            assert widget.tools_toolbar.widgetForAction(action).isVisible(), action.text()
        for button in (widget.pages_button, widget.annotate_button, widget.tools_button):
            assert button.isVisible() and button.text()
            menu = button.menu()
            menu.popup(button.mapToGlobal(QPoint(0, button.height())))
            QApplication.processEvents()
            assert 0 < menu.height() < 450 and menu.width() < 600
            for action, tile in menu.tiles.items():
                assert tile.isVisible() and not tile.icon().isNull()
                assert tile.isEnabled() == action.isEnabled()
                assert tile.fontMetrics().horizontalAdvance(tile.text()) < tile.width()
            menu.close()
        widget.resize(1024, 800)
        QTest.qWait(30)
        assert widget.tools_toolbar.widgetForAction(widget.a_edit_text).toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        assert widget.tools_toolbar.widgetForAction(widget.a_info).isVisible()
    finally:
        if widget.current:
            widget.current.close_document()
            widget.tabs.removeTab(0)
        widget.close()
        widget.deleteLater()
        app.processEvents()
