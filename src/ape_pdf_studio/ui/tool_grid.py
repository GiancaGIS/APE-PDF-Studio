"""Compact toolbar menus backed by the main window's shared actions."""
from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import (QGridLayout, QLabel, QMenu, QSizePolicy,
                               QToolButton, QWidget, QWidgetAction)

from .icons import icon


class ToolGrid(QMenu):
    columns = 3

    def __init__(self, parent, sections):
        super().__init__(parent)
        self.setObjectName("ToolGrid")
        panel = QWidget(self)
        layout = QGridLayout(panel)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(4)
        self.tiles = {}
        row = 0
        for title, tools in sections:
            heading = QLabel(title)
            heading.setObjectName("ToolGroup")
            layout.addWidget(heading, row, 0, 1, self.columns)
            row += 1
            for i, (action, label) in enumerate(tools):
                tile = QToolButton(panel)
                tile.setObjectName("ToolTile")
                tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                tile.setIconSize(QSize(26, 26))
                tile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                tile.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                tile.setText(label)
                tile.setAccessibleName(action.text().rstrip("…"))
                tile.setToolTip(action.toolTip())
                tile.installEventFilter(self)
                self.tiles[action] = tile
                action.changed.connect(lambda a=action: self._sync(a))
                self._sync(action)
                tile.clicked.connect(lambda checked=False, a=action: self._activate(a))
                layout.addWidget(tile, row + i // self.columns, i % self.columns)
            row += (len(tools) + self.columns - 1) // self.columns
        for column in range(self.columns):
            layout.setColumnStretch(column, 1)
        container = QWidgetAction(self)
        container.setDefaultWidget(panel)
        self.addAction(container)

    def _sync(self, action):
        tile = self.tiles[action]
        tile.setEnabled(action.isEnabled())
        tile.setIcon(action.icon())
        tile.setCheckable(action.isCheckable())
        tile.setChecked(action.isChecked())

    def _activate(self, action):
        # Close the popup before the command can open a modal window.
        self.close()
        if action.isEnabled():
            action.trigger()

    def _navigate(self, key):
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1,
                 Qt.Key.Key_Up: -self.columns, Qt.Key.Key_Down: self.columns,
                 Qt.Key.Key_Tab: 1, Qt.Key.Key_Backtab: -1}
        if key not in steps:
            return False
        tiles = list(self.tiles.values())
        current = next((i for i, tile in enumerate(tiles) if tile.hasFocus()), None)
        step = steps[key]
        start = current if current is not None else (-step if step > 0 else len(tiles)-1-step)
        for offset in range(1, len(tiles)+1):
            tile = tiles[(start + offset * step) % len(tiles)]
            if tile.isEnabled():
                tile.setFocus(Qt.FocusReason.TabFocusReason)
                break
        return True

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and watched in self.tiles.values():
            if self._navigate(event.key()):
                return True
            if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
                watched.click()
                return True
            if event.key() == Qt.Key.Key_Escape:
                self.close()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if not self._navigate(event.key()):
            super().keyPressEvent(event)


def grid_button(title, glyph, sections):
    button = QToolButton()
    button.setText(title)
    button.setToolTip(title)
    button.setAccessibleName(title)
    button.setIcon(icon(glyph))
    button.setIconSize(QSize(20, 20))
    button.setProperty("glyph", glyph)
    button.setObjectName("ToolGroupButton")
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    button.setMenu(ToolGrid(button, sections))
    return button
