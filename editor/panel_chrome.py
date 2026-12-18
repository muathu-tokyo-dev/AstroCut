"""Non-interactive focus outline and tab menus for Qt's native dock groups."""
from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen, QRegion
from PyQt6.QtWidgets import QApplication, QDockWidget, QMenu, QTabBar, QToolButton, QWidget

from . import theme


class PanelChrome(QWidget):
    """Draw over the dock and its sibling tab bar without changing their layout."""

    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.hide()
        self.host = window
        self.active = None
        self.refresh = QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.timeout.connect(self.sync)
        window.tabifiedDockWidgetActivated.connect(self.activate)
        QApplication.instance().installEventFilter(self)

    def activate(self, dock):
        self.active = dock
        self.refresh.start(0)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            if ((isinstance(obj, QTabBar) and obj.parentWidget() is self.host)
                    or (isinstance(obj, QWidget) and obj.objectName() in ("PanelTitle", "PanelTitleLabel")
                        and obj.window() is self.host)):
                dock = self.host.dock_at(event.globalPosition().toPoint())
                if dock:
                    self.host.toggle_maximize(dock)
                    return True
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn) and isinstance(obj, QWidget):
            if isinstance(obj, QTabBar) and obj.parentWidget() is self.host:
                if kind == QEvent.Type.MouseButtonPress:
                    dock = self.host.dock_at(event.globalPosition().toPoint())
                    if dock:
                        self.host.focus_panel(dock)
            elif obj.window() is self.host:
                while obj is not None and obj is not self.host:
                    if isinstance(obj, QDockWidget):
                        if kind == QEvent.Type.MouseButtonPress:
                            self.host.focus_panel(obj)
                        else:
                            self.activate(obj)
                        break
                    obj = obj.parentWidget()
        elif kind in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show, QEvent.Type.Hide):
            if isinstance(obj, (QDockWidget, QTabBar)) and obj.parentWidget() is self.host:
                self.refresh.start(0)
        return False

    def resizeEvent(self, event):
        # Moving the focus border must never invalidate the underlying video
        # or the entire timeline. Leave the interior outside the widget mask.
        self.setMask(QRegion(self.rect()) - QRegion(self.rect().adjusted(2, 2, -2, -2)))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(QPen(QColor(theme.ACCENT), 2))
        p.drawRect(self.rect().adjusted(1, 1, -1, -1))
        p.end()

    def _menu(self, bar, dock):
        side = QTabBar.ButtonPosition.RightSide
        for i in range(bar.count()):
            b = bar.tabButton(i, side)
            if i == bar.currentIndex():
                if b is None:
                    b = QToolButton(bar)
                    b.setObjectName("DockTabMenu")
                    b.setFixedSize(18, 16)
                    b.setIcon(theme.icon("menu", 14, theme.TEXT_DIM))
                    b.setToolTip("Panel menu")
                    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                    menu = QMenu(b)
                    menu.aboutToShow.connect(lambda menu=menu: self.host.fill_panel_menu(
                        menu, self.host.docks[menu.property("panelKey")]))
                    b.setMenu(menu)
                    bar.setTabButton(i, side, b)
                b.menu().setProperty("panelKey", dock.objectName())
            elif b and b.objectName() == "DockTabMenu":
                bar.setTabButton(i, side, None)
                b.deleteLater()

    def _overflow(self, bar):
        """Premiere's ">>" at the end of a panel group too narrow for its tabs: a menu of every panel in the
        group (Qt still scrolls the chosen tab into view). Each tab's tooltip is its full name."""
        for i in range(bar.count()):
            if bar.tabToolTip(i) != bar.tabText(i):
                bar.setTabToolTip(i, bar.tabText(i))
        b = bar.findChild(QToolButton, "DockTabOverflow")
        if b is None:
            b = QToolButton(bar)
            b.setObjectName("DockTabOverflow")
            b.setText("\u00bb")
            b.setToolTip("More panels in this group")
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(b)
            menu.aboutToShow.connect(lambda bar=bar, menu=menu: self.fill_overflow(bar, menu))
            b.setMenu(menu)
        over = bar.sizeHint().width() > bar.width() + 1
        b.setGeometry(bar.width() - 20, 0, 20, bar.height())
        b.setVisible(over)
        if over:
            b.raise_()

    def fill_overflow(self, bar, menu):
        menu.clear()
        for i in range(bar.count()):
            a = menu.addAction(bar.tabText(i), lambda i=i, bar=bar: self.pick(bar, i))
            a.setCheckable(True)
            a.setChecked(i == bar.currentIndex())

    def pick(self, bar, i):
        """Bring a panel of the group to the front (the overflow menu, like clicking its tab)."""
        title = bar.tabText(i)
        bar.setCurrentIndex(i)
        dock = next((d for d in self.host.docks.values() if d.windowTitle() == title), None)
        if dock is not None:
            dock.raise_()
            self.host.focus_panel(dock)

    def sync(self):
        docks = {d.windowTitle(): d for d in self.host.docks.values() if d.isVisible() and not d.isFloating()}
        tabs = {}
        for bar in self.host.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if not bar.isVisible() or bar.currentIndex() < 0:
                continue
            dock = docks.get(bar.tabText(bar.currentIndex()))
            # Qt retains old tab bars during restoreState. Only decorate the
            # strip immediately above the currently visible dock.
            if dock and bar.geometry().bottom() + 1 == dock.y() and bar.x() == dock.x():
                self._menu(bar, dock)
                self._overflow(bar)
                tabs[dock] = bar
        dock = self.active
        if dock not in docks.values() or dock.visibleRegion().isEmpty():
            self.hide()
            return
        rect = dock.geometry()
        if dock in tabs:
            rect = rect.united(tabs[dock].geometry())
        self.setGeometry(rect)
        self.raise_()
        self.show()
