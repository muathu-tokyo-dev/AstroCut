"""Dark NLE theme: palette, stylesheet and icons drawn in code."""
from __future__ import annotations

import os
import tempfile
import sys
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF

# Logical pixels. Qt applies the display scale exactly once.
WORKSPACE_HEIGHT = 36
DOCK_GAP = 5
FOCUS_EDGE = 2
PANEL_ICON = 14
TAB_OVERFLOW = 22
TAB_PAD = 5
PANEL_ROW = 24

# ------------------------------------------------------------------ palette
GUTTER = "#161616"       # space between panels
PANEL = "#232323"
BG = PANEL
PANEL_HEAD = "#282828"   # section headers
FIELD = "#1b1b1b"        # input fields
BORDER = "#121212"
LINE = "#343434"         # subtle separators inside panels
TEXT = "#cecece"
TEXT_DIM = "#a5a5a5"
TEXT_BRIGHT = "#ececec"
ACCENT = "#1473e6"
ACCENT_2 = "#52a9ff"
HOVER = "#383838"
PRESSED = "#454545"
DISABLED = "#737373"
SELECTION = "#375876"
UI_SIZE = 12
PLAYHEAD = "#3f97f6"
TIMELINE_BG = "#1d1d1d"
TRACK_HEAD = "#262626"
LINUX = sys.platform.startswith("linux")
UI_FONT = "DejaVu Sans" if LINUX else "Segoe UI"
MONO_FONT = "DejaVu Sans Mono" if LINUX else "Consolas"


def _linux_fonts():
    from PyQt6.QtGui import QFontDatabase
    root = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    for file in sorted(root.glob("*.tt[fc]")):
        if QFontDatabase.addApplicationFont(str(file)) < 0:
            print(f"Cannot load font {file.name}", file=sys.stderr)
    for family in ("Segoe UI", "Arial", "Tahoma"):
        QFont.insertSubstitution(family, UI_FONT)
    QFont.insertSubstitution("Consolas", MONO_FONT)
    QFont.insertSubstitution("Times New Roman", "DejaVu Serif")

OFFLINE_RED = "#b3261e"     # Media Offline: Project items, timeline clips, monitor frame

CLIP_COLORS = {
    "video": QColor(58, 138, 150),    # teal
    "image": QColor(197, 114, 199),   # magenta
    "text": QColor(186, 104, 190),
    "shape": QColor(186, 104, 190),
    "color": QColor(214, 128, 205),
    "adjust": QColor(226, 140, 222),
    "nest": QColor(176, 168, 72),     # nested sequence: olive
    "bars": QColor(150, 150, 150),    # synthetic: Bars and Tone / Counting Leader
    "leader": QColor(150, 150, 150),
    "audio": QColor(48, 112, 72),     # green
    "caption": QColor(214, 122, 52),  # orange
}

# Clip > Label colors (Premiere's names)
LABELS = {"Violet": "#a48fe0", "Iris": "#6a86d6", "Caribbean": "#22b79c", "Lavender": "#d88ad8",
          "Cerulean": "#2a9fd8", "Forest": "#5f9e3e", "Rose": "#e0708e", "Mango": "#e8a23c",
          "Purple": "#8f57cf", "Blue": "#3c62cc", "Teal": "#35a5a5", "Magenta": "#cc4fa8",
          "Tan": "#c3a27a", "Green": "#3a9e4a", "Brown": "#87634a", "Yellow": "#d8c83c"}


def swatch(color: str, size: int = 12):
    """A small square of a color, for menus (Label)."""
    pm = QPixmap(size, size)
    pm.fill(QColor(color))
    return QIcon(pm)


_ASSET_DIR = os.path.join(tempfile.gettempdir(), "astrocut_ui")


def _asset(name: str, w: int, h: int, draw) -> str:
    """Render a tiny PNG once (for stylesheet url()) and return its path with forward slashes."""
    os.makedirs(_ASSET_DIR, exist_ok=True)
    path = os.path.join(_ASSET_DIR, name)
    pm = QPixmap(w * 2, h * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(2, 2)
    draw(p)
    p.end()
    pm.save(path, "PNG")
    # Quote the URL argument. A temp directory containing # or braces can
    # otherwise cause Qt to discard every style following the first icon.
    return '"' + path.replace("\\", "/") + '"'


def _check(p: QPainter):
    pen = QPen(QColor("#1b1b1b"), 2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawPolyline(QPolygonF([QPointF(3.2, 7.2), QPointF(5.8, 9.8), QPointF(10.8, 4.2)]))


def _chev(color: str, down: bool):
    def draw(p: QPainter):
        pen = QPen(QColor(color), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if down:
            p.drawPolyline(QPolygonF([QPointF(3, 5), QPointF(6, 8), QPointF(9, 5)]))
        else:
            p.drawPolyline(QPolygonF([QPointF(5, 3), QPointF(8, 6), QPointF(5, 9)]))
    return draw


def _build_style() -> str:
    check = _asset("check.png", 14, 14, _check)
    down = _asset("down.png", 12, 12, _chev("#b0b0b0", True))
    closed = _asset("branch_closed.png", 12, 12, _chev("#a0a0a0", False))
    opened = _asset("branch_open.png", 12, 12, _chev("#a0a0a0", True))
    up = _asset("up.png", 12, 12, lambda p: (p.setPen(QPen(QColor("#b0b0b0"), 1.5)),
                                              p.drawPolyline(QPolygonF([QPointF(3, 7), QPointF(6, 4),
                                                                        QPointF(9, 7)]))))
    return f"""
* {{ font-family: '{UI_FONT}'; font-size: {UI_SIZE}px; color: {TEXT}; }}
QMainWindow {{ background: {GUTTER}; }}
QWidget {{ background: {PANEL}; }}
QMainWindow::separator {{ background: {GUTTER}; width: {DOCK_GAP}px; height: {DOCK_GAP}px; }}
#RowDivider {{ background: {GUTTER}; }}
#RowDivider:hover, QMainWindow::separator:hover {{ background: #406584; }}
QDockWidget {{ border: none; }}
QDockWidget > QWidget {{ background: {PANEL}; border: none; }}
QLabel {{ background: transparent; }}

/* ---------- panel tabs */
QTabBar {{ background: {PANEL}; qproperty-drawBase: 0; }}
QMainWindow > QTabBar {{ qproperty-elideMode: ElideNone; qproperty-usesScrollButtons: true; }}
/* the scroll arrows give way to the >> menu (PanelChrome._overflow), which sits in the room they keep */
QMainWindow > QTabBar::scroller {{ width: {TAB_OVERFLOW}px; }}
QMainWindow > QTabBar QToolButton#ScrollLeftButton, QMainWindow > QTabBar QToolButton#ScrollRightButton {{ max-width: 0px; }}
QToolButton#DockTabOverflow {{ background: {PANEL}; color: {TEXT_DIM}; border: none; font-weight: bold; }}
QToolButton#DockTabOverflow:hover {{ color: {TEXT_BRIGHT}; background: {HOVER}; }}
QToolButton#DockTabOverflow::menu-indicator {{ image: none; width: 0; }}
QTabBar QToolButton {{ background: {PANEL}; border: none; padding: 0; }}
QTabBar::tab:disabled {{ color: {DISABLED}; }}
QTabBar::tab {{ background: {PANEL}; color: {TEXT_DIM}; padding: {TAB_PAD}px 8px 4px;
               border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ background: {PANEL}; color: {TEXT_BRIGHT}; border-bottom: 2px solid #d8d8d8; }}
QTabBar::tab:hover:!selected {{ color: {TEXT_BRIGHT}; background: {HOVER}; }}
QTabBar#SequenceTabs {{ background: transparent; }}
QTabBar#SequenceTabs QToolButton#SequenceClose {{
    background: transparent; color: #d5d5d5; font-size: 16px; padding: 0; border: none; border-radius: 0;
}}
QTabBar#SequenceTabs QToolButton#SequenceClose:hover {{ background: #c42b1c; color: white; }}
QTabBar#SequenceTabs::tab {{ padding: 5px 10px 4px; background: transparent; }}
QTabBar#SequenceTabs::tab:selected {{ color: {TEXT_BRIGHT}; border-bottom: 2px solid #d8d8d8; }}
QTabWidget::pane {{ border: none; }}
#PanelTitle {{ background: {PANEL}; border-bottom: 1px solid #1a1a1a; }}
#PanelTitleLabel {{ color: {TEXT_BRIGHT}; padding: 5px 4px 4px 10px; border-bottom: 2px solid #d8d8d8; }}
#PanelMenu {{ background: transparent; border: none; padding: 0 6px 0 2px; }}
#PanelMenu::menu-indicator, #DockTabMenu::menu-indicator {{ image: none; width: 0; }}
#DockTabMenu {{ background: transparent; border: none; padding: 0; }}
#DockTabMenu:hover, #PanelMenu:hover {{ background: {HOVER}; }}

/* ---------- top bars */
QMenuBar {{ background: {GUTTER}; padding: 1px 4px; }}
QMenuBar::item {{ padding: 3px 8px; background: transparent; color: #b8b8b8; border-radius: 3px; }}
QMenuBar::item:selected {{ background: #2e2e2e; color: white; }}
QToolBar {{ background: {GUTTER}; border: none; spacing: 0; }}
#WorkspaceBar, #WorkspaceBar QLabel {{ background: {GUTTER}; }}
#Logo {{ background: transparent; }}
#WsButton {{ background: transparent; border: none; color: {TEXT_DIM}; padding: 5px 9px; font-size: 13px;
            border-radius: 0; }}
#WsButton:hover {{ color: #ffffff; background: transparent; }}
#WsButton:checked {{ color: {ACCENT_2}; border-bottom: 2px solid {ACCENT_2}; padding-bottom: 3px; }}
#WsMenu {{ background: transparent; border: none; padding: 2px; margin-left: -6px; margin-right: 6px; }}
#WsMenu::menu-indicator {{ image: none; width: 0; }}
#HomeButton {{ background: transparent; border: none; border-radius: 4px; padding: 5px; }}
#HomeButton:hover {{ background: #2e2e2e; }}
#WorkspaceAction {{ background: transparent; border: none; padding: 0; border-radius: 4px; }}
#WorkspaceAction:hover {{ background: #303030; }}
#WorkspaceAction:pressed {{ background: #414141; }}
#BrowseButton {{ background: transparent; border: none; border-radius: 4px; padding: 3px; margin-left: 4px; }}
#BrowseButton:hover {{ background: #2e2e2e; }}
#MonitorSettings {{ background: transparent; border: none; padding: 3px; }}
#MonitorSettings::menu-indicator {{ image: none; width: 0; }}
#MonitorSettings:hover {{ background: #2e2e2e; border-radius: 3px; }}
#WsMenuGlyph {{ color: {ACCENT_2}; }}

QMenu {{ background: #262626; border: 1px solid #3a3a3a; padding: 4px 0; }}
QMenu::item {{ padding: 5px 28px 5px 22px; background: transparent; }}
QMenu::item:selected {{ background: {ACCENT}; color: white; }}
QMenu::item:disabled {{ color: #5f5f5f; }}
QMenu::separator {{ height: 1px; background: #383838; margin: 4px 10px; }}
QMenu::indicator {{ width: 12px; height: 12px; left: 6px; }}
QMenu::indicator:checked {{ image: url({check}); background: #d8d8d8; border-radius: 2px; }}
QToolTip {{ background: #2a2a2a; color: #eeeeee; border: 1px solid #454545; padding: 4px 6px; }}

/* ---------- buttons */
QPushButton {{ background: transparent; border: 1px solid #6b6b6b; border-radius: 11px; padding: 3px 14px;
              color: #d6d6d6; min-height: 16px; }}
QPushButton:hover {{ border-color: #a8a8a8; color: #ffffff; }}
QPushButton:pressed {{ background: #3a3a3a; }}
QPushButton:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: white; }}
QPushButton:disabled {{ color: #5a5a5a; border-color: #3a3a3a; }}
QPushButton:default, QPushButton#Primary {{ background: {ACCENT}; border-color: {ACCENT}; color: white; }}
QPushButton#Primary:hover, QPushButton:default:hover {{ background: #2680eb; border-color: #2680eb; }}
QPushButton#Primary:pressed, QPushButton:default:pressed {{ background: #0d5fbd; border-color: #0d5fbd; }}
QPushButton#Primary:disabled, QPushButton:default:disabled, QPushButton:checked:disabled {{
    background: {HOVER}; border-color: {HOVER}; color: {TEXT_DIM}; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 3px; padding: 2px; }}
QToolButton:hover:enabled {{ background: {HOVER}; color: white; }}
QToolButton:checked:enabled {{ background: #303943; color: {ACCENT_2}; }}
QToolButton:checked:hover:enabled {{ background: {SELECTION}; }}
QToolButton:pressed:enabled, QToolButton:checked:pressed:enabled {{ background: {PRESSED}; }}
QToolButton:focus, QPushButton:focus {{ border-color: {ACCENT_2}; }}
QToolButton:disabled, QLabel:disabled, QCheckBox:disabled, QRadioButton:disabled {{ color: {DISABLED}; }}
QToolButton#LookThumb {{ border: 1px solid #333333; border-radius: 4px; color: {TEXT_DIM}; padding-top: 4px; }}
QToolButton#LookThumb:hover {{ border-color: #7a7a7a; color: {TEXT_BRIGHT}; background: #2a2a2a; }}
QToolButton#Toggle {{ border: 1px solid #4a4a4a; padding: 2px 8px; color: {TEXT_DIM}; }}
QToolButton#Toggle:checked {{ color: {ACCENT_2}; border-color: {ACCENT}; }}

/* ---------- fields */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {FIELD}; border: 1px solid #3c3c3c; border-radius: 2px; padding: 2px 5px;
    selection-background-color: {ACCENT}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:hover:!focus, QComboBox:hover:!focus, QSpinBox:hover:!focus, QDoubleSpinBox:hover:!focus {{
    border-color: {DISABLED}; }}
QLineEdit#Search {{ border-radius: 2px; padding-left: 6px; }}
QComboBox {{ padding-right: 22px; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox::down-arrow {{ image: url({down}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: #262626; border: 1px solid #3a3a3a; outline: 0;
    selection-background-color: {ACCENT}; selection-color: white; padding: 2px; }}
QSpinBox, QDoubleSpinBox {{ color: {ACCENT_2}; padding-right: 16px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    border: none; width: 14px; background: transparent; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({up}); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({down}); width: 10px; height: 10px; }}
QDoubleSpinBox#Value, QSpinBox#Value {{ background: transparent; border: 1px solid transparent; padding: 1px 2px;
    color: {ACCENT_2}; }}
QDoubleSpinBox#Value:hover, QSpinBox#Value:hover {{ border-color: #3c3c3c; }}
QDoubleSpinBox#Value:focus, QSpinBox#Value:focus {{ border-color: {ACCENT}; background: {FIELD}; }}
#EffectControls QDoubleSpinBox#Value:hover:!focus, #EffectControls QSpinBox#Value:hover:!focus {{
    border-color: transparent; background: transparent; }}
QDoubleSpinBox#Value::up-button, QDoubleSpinBox#Value::down-button,
QSpinBox#Value::up-button, QSpinBox#Value::down-button {{ width: 0; border: none; }}
QDoubleSpinBox#Value::up-arrow, QDoubleSpinBox#Value::down-arrow,
QSpinBox#Value::up-arrow, QSpinBox#Value::down-arrow {{ image: none; width: 0; height: 0; }}

QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid #8a8a8a; background: transparent;
                       border-radius: 2px; }}
QCheckBox::indicator:hover {{ border-color: #c8c8c8; }}
QCheckBox::indicator:checked {{ background: #d8d8d8; border-color: #d8d8d8; image: url({check}); }}
QCheckBox::indicator:disabled {{ border-color: #4a4a4a; }}
QRadioButton::indicator {{ width: 13px; height: 13px; border: 1px solid #8a8a8a; border-radius: 7px; }}
QRadioButton::indicator:checked {{ background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
    stop:0 #e0e0e0, stop:0.45 #e0e0e0, stop:0.55 transparent); border-color: #d8d8d8; }}

QSlider {{ background: transparent; min-height: 18px; }}
QSlider::groove:horizontal {{ height: 2px; background: #4a4a4a; border-radius: 1px; }}
QSlider::sub-page:horizontal {{ background: #4a4a4a; border-radius: 1px; }}
QSlider::handle:horizontal {{ background: {PANEL}; border: 2px solid #cfcfcf; width: 8px; height: 8px;
                             margin: -6px 0; border-radius: 6px; }}
QSlider::handle:horizontal:hover {{ border-color: #ffffff; }}
QSlider::handle:horizontal:disabled {{ border-color: #555555; }}
QSlider::groove:vertical {{ width: 3px; background: #3a3a3a; border-radius: 1px; }}
QSlider::handle:vertical {{ background: #d8d8d8; height: 8px; width: 18px; margin: 0 -8px; border-radius: 2px; }}

QScrollBar:horizontal {{ height: 12px; background: {PANEL}; margin: 0; }}
QScrollBar:vertical {{ width: 12px; background: {PANEL}; margin: 0; }}
QScrollBar::handle {{ background: #464646; border-radius: 4px; border: 2px solid {PANEL}; min-width: 24px;
                     min-height: 24px; }}
QScrollBar::handle:hover {{ background: #5e5e5e; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QAbstractScrollArea {{ border: none; }}
QScrollArea {{ background: {PANEL}; }}

/* ---------- lists */
QTreeWidget, QTreeView, QListWidget, QListView, QTableWidget {{ background: {PANEL}; border: none;
    alternate-background-color: #272727; outline: 0; }}
QTreeView::item, QListView::item {{ padding: 3px 2px; }}
QTreeView::item:hover, QListView::item:hover, QTableWidget::item:hover {{ background: #2c2c2c; }}
QTreeView::item:selected, QListView::item:selected, QTableWidget::item:selected {{ background: {SELECTION};
    color: white; }}
QTreeView::branch {{ background: transparent; }}
QTreeView::branch:has-children:closed {{ image: url({closed}); }}
QTreeView::branch:has-children:open {{ image: url({opened}); }}
QHeaderView {{ background: {PANEL}; }}
QHeaderView::section {{ background: {PANEL}; color: {TEXT_DIM}; border: none; border-right: 1px solid #1a1a1a;
    border-bottom: 1px solid #1a1a1a; padding: 3px 4px; }}

QGroupBox {{ border: none; border-top: 1px solid {LINE}; margin-top: 16px; padding-top: 6px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 0; padding: 0 6px 0 0; color: {TEXT_BRIGHT}; }}
QProgressBar {{ background: {FIELD}; border: none; border-radius: 3px; text-align: center; height: 6px;
               color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QStatusBar {{ background: {GUTTER}; color: {TEXT_DIM}; }}
QStatusBar::item {{ border: none; }}
QSplitter::handle {{ background: {GUTTER}; }}
QDialog {{ background: {PANEL}; }}

/* ---------- sections & labels */
#SectionHeader {{ background: {PANEL_HEAD}; border-top: 1px solid #1a1a1a; }}
#SectionHeader:hover {{ background: {HOVER}; }}
#SectionTitle {{ color: {TEXT_BRIGHT}; font-weight: 600; background: transparent; }}
#SubHeader {{ background: #2b2b2b; color: {TEXT_BRIGHT}; padding: 4px 8px; font-weight: 600; }}
#Timecode {{ color: {ACCENT_2}; font-family: '{MONO_FONT}'; font-size: 18px; font-weight: 700; background: transparent; }}
#TimecodeSmall {{ color: {ACCENT_2}; font-size: 12px; font-weight: 700; background: transparent; }}
#Duration {{ color: #e4e4e4; font-family: '{MONO_FONT}'; font-size: 14px; font-weight: 400; background: transparent; }}
#Value {{ color: {ACCENT_2}; background: transparent; }}
#Dim {{ color: {TEXT_DIM}; background: transparent; }}

/* ---------- home screen */
#HomeSide {{ background: {GUTTER}; border-right: 1px solid #0c0c0c; }}
#HomeSide QLabel {{ background: transparent; }}
#HomeBrand {{ color: {TEXT_BRIGHT}; font-size: 20px; font-weight: 600; }}
#HomeTitle {{ color: {TEXT_BRIGHT}; font-size: 18px; font-weight: 600; background: transparent; }}
QPushButton#HomeAction {{ text-align: left; padding: 7px 12px; border-radius: 4px; }}
QPushButton#HomeLink {{ background: transparent; border: none; color: {ACCENT_2}; text-align: left; padding: 2px 0; }}
QPushButton#HomeLink:hover {{ text-decoration: underline; }}
#RecoveryBar {{ background: #3a3220; border: 1px solid #6b5a2a; border-radius: 4px; }}
#RecoveryBar QLabel {{ color: #f0d79a; background: transparent; }}
QListView#Recent {{ background: {PANEL}; border: none; outline: none; }}
#DropZone {{ border: 1px dashed #555; border-radius: 6px; background: {FIELD}; }}
#DropZone[hover="true"] {{ border-color: {ACCENT}; background: #1d2633; }}
#ErrorText {{ color: #ff7b72; background: transparent; }}
"""


def apply_theme(app):
    if LINUX and not app.property("astrocutFonts"):
        _linux_fonts()
        app.setProperty("astrocutFonts", True)
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in [
        (QPalette.ColorRole.Window, PANEL), (QPalette.ColorRole.WindowText, TEXT),
        (QPalette.ColorRole.Base, FIELD), (QPalette.ColorRole.AlternateBase, "#272727"),
        (QPalette.ColorRole.Text, TEXT), (QPalette.ColorRole.Button, "#2e2e2e"),
        (QPalette.ColorRole.ButtonText, TEXT), (QPalette.ColorRole.Highlight, ACCENT),
        (QPalette.ColorRole.HighlightedText, "#fff"), (QPalette.ColorRole.ToolTipBase, "#2a2a2a"),
        (QPalette.ColorRole.ToolTipText, "#eee"), (QPalette.ColorRole.PlaceholderText, TEXT_DIM),
        (QPalette.ColorRole.Link, ACCENT_2), (QPalette.ColorRole.Mid, "#3a3a3a"),
        (QPalette.ColorRole.Dark, GUTTER), (QPalette.ColorRole.Light, "#3a3a3a"),
    ]:
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(_build_style())
    f = QFont(UI_FONT)
    f.setPixelSize(UI_SIZE)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    app.setFont(f)


# ------------------------------------------------------------------ icons
def icon(name: str, size: int = 20, color: str = TEXT, on_color: str | None = None) -> QIcon:
    """Line icon drawn with QPainter. on_color: colour used when a checkable button is checked."""
    ic = QIcon()
    ic.addPixmap(_icon_pixmap(name, size, color), QIcon.Mode.Normal, QIcon.State.Off)
    for state in (QIcon.State.Off, QIcon.State.On):
        ic.addPixmap(_icon_pixmap(name, size, DISABLED), QIcon.Mode.Disabled, state)
    if color == TEXT:
        ic.addPixmap(_icon_pixmap(name, size, TEXT_BRIGHT), QIcon.Mode.Active, QIcon.State.Off)
        ic.addPixmap(_icon_pixmap(name, size, on_color or ACCENT_2), QIcon.Mode.Active, QIcon.State.On)
    ic.addPixmap(_icon_pixmap(name, size, on_color or color), QIcon.Mode.Normal, QIcon.State.On)
    return ic


_ICON_CACHE: dict = {}


def _icon_pixmap(name: str, size: int, color: str) -> QPixmap:
    """Cached: panels that rebuild (Effect Controls after every undo) ask for the same icons again and again."""
    key = (name, size, color)
    pm = _ICON_CACHE.get(key)
    if pm is None:
        pm = _ICON_CACHE[key] = _draw_icon(name, size, color)
    return pm


def _draw_icon(name: str, size: int, color: str) -> QPixmap:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size * 2 / 20, size * 2 / 20)
    col = QColor(color)
    pen = QPen(col, 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    def poly(pts, fill=False):
        if fill:
            p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
        p.setBrush(Qt.BrushStyle.NoBrush)

    def line(x1, y1, x2, y2):
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def bar(x, y1=5, y2=15, w=1.8):
        p.fillRect(QRectF(x - w / 2, y1, w, y2 - y1), col)

    if name == "select":
        poly([(4, 2), (4, 18), (8, 14), (11, 19), (13, 18), (10, 13), (17, 13)], fill=True)
    elif name == "ripple":
        bar(10, 2, 18)
        poly([(1, 10), (8, 6), (8, 14)], fill=True)
        poly([(19, 10), (12, 6), (12, 14)], fill=True)
    elif name == "rolling":
        line(10, 3, 10, 17)
        poly([(8.5, 10), (3, 6), (3, 14)], fill=True)
        poly([(11.5, 10), (17, 6), (17, 14)], fill=True)
    elif name == "rate":
        line(3, 10, 17, 10)
        poly([(3, 10), (7, 7), (7, 13)], fill=True)
        poly([(17, 10), (13, 7), (13, 13)], fill=True)
        line(3, 4, 3, 16)
        line(17, 4, 17, 16)
    elif name == "razor":
        p.save()
        p.translate(10, 10)
        p.rotate(43)
        path = QPainterPath()
        path.addRoundedRect(QRectF(-8, -4.8, 16, 9.6), 1.5, 1.5)
        path.addRoundedRect(QRectF(-4, -.85, 8, 1.7), .8, .8)
        p.fillPath(path, col)
        p.restore()
    elif name == "slip":
        bar(2, 4, 16)
        bar(18, 4, 16)
        line(5, 10, 15, 10)
        for x, dx in ((4, 4), (16, -4)):
            poly([(x, 10), (x+dx, 7), (x+dx, 13)], fill=True)
    elif name == "slide":
        p.drawRect(QRectF(2, 7, 4, 6))
        p.drawRect(QRectF(14, 7, 4, 6))
        p.setBrush(col)
        p.drawRect(QRectF(7.5, 6, 5, 8))
        p.setBrush(Qt.BrushStyle.NoBrush)
    elif name == "hand":
        path = QPainterPath()
        path.moveTo(6, 17)
        path.lineTo(4, 11)
        path.quadTo(4, 9.5, 5.5, 10)
        path.lineTo(7, 12)
        path.lineTo(7, 4)
        path.quadTo(8, 2.8, 9, 4)
        path.lineTo(9, 9)
        path.lineTo(9, 3)
        path.quadTo(10, 1.8, 11, 3)
        path.lineTo(11, 9)
        path.lineTo(11, 4)
        path.quadTo(12, 2.8, 13, 4)
        path.lineTo(13, 9.5)
        path.lineTo(13, 6)
        path.quadTo(14, 4.8, 15, 6)
        path.lineTo(15, 13)
        path.quadTo(15, 17, 12, 17)
        path.closeSubpath()
        p.fillPath(path, col)
    elif name == "type":
        f = QFont("Times New Roman")
        f.setPixelSize(19)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, 20, 20), Qt.AlignmentFlag.AlignCenter, "T")
    elif name == "up":
        poly([(10, 6), (15.5, 13), (4.5, 13)], fill=True)
    elif name == "down":
        poly([(10, 14), (15.5, 7), (4.5, 7)], fill=True)
    elif name == "track_fwd":
        p.setPen(QPen(col, 1.2, Qt.PenStyle.DashLine))
        p.drawRect(QRectF(2, 4, 10, 12))
        p.setPen(pen)
        line(6, 10, 17, 10)
        poly([(17, 10), (13, 7), (13, 13)], fill=True)
    elif name == "rect":
        p.drawRect(QRectF(3, 3, 14, 14))
    elif name == "ellipse":
        p.drawEllipse(QRectF(3, 4.5, 14, 11))
    elif name == "zoom":
        p.drawEllipse(QRectF(3, 3, 10, 10))
        pen2 = QPen(col, 2.4)
        pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen2)
        line(11.8, 11.8, 16.5, 16.5)
        p.setPen(pen)
        line(5.5, 8, 10.5, 8)
        line(8, 5.5, 8, 10.5)
    elif name == "pen":
        poly([(2, 18), (5, 9), (12, 5), (15, 8), (11, 15)], fill=True)
        line(13, 3, 17, 7)
        line(4, 16, 8, 12)
    elif name == "audio":
        poly([(3, 8), (7, 8), (11, 4), (11, 16), (7, 12), (3, 12)], fill=True)
        path = QPainterPath()
        path.moveTo(13.5, 7)
        path.quadTo(15.5, 10, 13.5, 13)
        p.drawPath(path)
        path = QPainterPath()
        path.moveTo(15.5, 5)
        path.quadTo(19, 10, 15.5, 15)
        p.drawPath(path)
    elif name == "lock":
        p.drawRoundedRect(QRectF(5, 9, 10, 8), 1.5, 1.5)
        path = QPainterPath()
        path.moveTo(7, 9)
        path.lineTo(7, 6.5)
        path.arcTo(QRectF(7, 3.5, 6, 6), 180, -180)
        path.lineTo(13, 9)
        p.drawPath(path)
    elif name == "unlock":
        p.drawRoundedRect(QRectF(5, 9, 10, 8), 1.5, 1.5)
        path = QPainterPath()
        path.moveTo(7, 9)
        path.lineTo(7, 6.5)
        path.arcTo(QRectF(7, 3.5, 6, 6), 180, -150)
        p.drawPath(path)
    elif name == "eye":
        path = QPainterPath()
        path.moveTo(2, 10)
        path.quadTo(10, 2, 18, 10)
        path.quadTo(10, 18, 2, 10)
        p.drawPath(path)
        p.setBrush(col)
        p.drawEllipse(QPointF(10, 10), 2.6, 2.6)
    elif name == "eye_off":
        path = QPainterPath()
        path.moveTo(2, 10)
        path.quadTo(10, 2, 18, 10)
        path.quadTo(10, 18, 2, 10)
        p.drawPath(path)
        line(4, 16, 16, 4)
    elif name == "filmstrip":
        p.drawRoundedRect(QRectF(3, 5, 14, 10), 1.5, 1.5)
        for x in (6, 10, 14):
            line(x, 5, x, 6.5)
            line(x, 13.5, x, 15)
    elif name == "mic":
        p.drawRoundedRect(QRectF(8, 3, 4, 8.5), 2, 2)
        path = QPainterPath()
        path.moveTo(5.5, 9.5)
        path.quadTo(5.5, 14.5, 10, 14.5)
        path.quadTo(14.5, 14.5, 14.5, 9.5)
        p.drawPath(path)
        line(10, 14.5, 10, 17)
    elif name == "stopwatch":
        p.drawEllipse(QRectF(4, 5, 12, 12))
        line(10, 11, 10, 7.5)
        line(8, 3, 12, 3)
        line(10, 3, 10, 5)
    elif name == "diamond":
        poly([(10, 3), (17, 10), (10, 17), (3, 10)], fill=True)
    elif name == "prev":
        poly([(13, 4), (6, 10), (13, 16)], fill=True)
    elif name == "next":
        poly([(7, 4), (14, 10), (7, 16)], fill=True)
    elif name == "marker":
        poly([(5, 3), (15, 3), (15, 12), (10, 17), (5, 12)], fill=True)
    elif name == "in":
        line(7.5, 3.5, 7.5, 16.5)
        line(7.5, 3.5, 12.5, 3.5)
        line(7.5, 16.5, 12.5, 16.5)
    elif name == "out":
        line(12.5, 3.5, 12.5, 16.5)
        line(12.5, 3.5, 7.5, 3.5)
        line(12.5, 16.5, 7.5, 16.5)
    elif name == "play":
        poly([(6.5, 4), (16, 10), (6.5, 16)], fill=True)
    elif name == "pause":
        p.fillRect(QRectF(5.5, 4.5, 3, 11), col)
        p.fillRect(QRectF(11.5, 4.5, 3, 11), col)
    elif name == "step_back":
        bar(5.5)
        poly([(15, 5), (8, 10), (15, 15)], fill=True)
    elif name == "step_fwd":
        bar(14.5)
        poly([(5, 5), (12, 10), (5, 15)], fill=True)
    elif name == "to_in":
        line(4, 4, 4, 16)
        line(4, 4, 6.5, 4)
        line(4, 16, 6.5, 16)
        poly([(16, 5), (9, 10), (16, 15)], fill=True)
    elif name == "to_out":
        line(16, 4, 16, 16)
        line(16, 4, 13.5, 4)
        line(16, 16, 13.5, 16)
        poly([(4, 5), (11, 10), (4, 15)], fill=True)
    elif name == "prev_edit":
        bar(4)
        poly([(11, 5), (5.5, 10), (11, 15)], fill=True)
        poly([(17, 5), (11.5, 10), (17, 15)], fill=True)
    elif name == "next_edit":
        bar(16)
        poly([(3, 5), (8.5, 10), (3, 15)], fill=True)
        poly([(9, 5), (14.5, 10), (9, 15)], fill=True)
    elif name == "lift":
        p.drawRect(QRectF(2.5, 12, 15, 5))
        poly([(10, 2.5), (6, 7), (14, 7)], fill=True)
        line(10, 7, 10, 10)
    elif name == "compare":
        p.drawRect(QRectF(2, 5, 7, 10))
        p.drawRect(QRectF(11, 5, 7, 10))
        line(10, 3, 10, 17)
    elif name == "extract":
        p.drawRect(QRectF(2.5, 12, 6, 5))
        p.drawRect(QRectF(11.5, 12, 6, 5))
        poly([(10, 2.5), (6, 7), (14, 7)], fill=True)
        line(10, 7, 10, 10)
    elif name in ("sync", "sync_off"):
        for y in (4, 11):
            p.drawRect(QRectF(3, y, 11, 4))
        line(16, 6, 18, 10)
        line(18, 10, 16, 13)
        if name == "sync_off":
            line(3, 17, 17, 3)
    elif name == "insert":
        p.drawRect(QRectF(2.5, 12, 6, 5))
        p.drawRect(QRectF(11.5, 12, 6, 5))
        poly([(10, 11), (6.5, 5), (13.5, 5)], fill=True)
        line(10, 2.5, 10, 6)
    elif name == "overwrite":
        p.drawRect(QRectF(2.5, 12, 15, 5))
        p.fillRect(QRectF(7, 12, 6, 5), col)
        poly([(10, 10.5), (6.5, 5), (13.5, 5)], fill=True)
        line(10, 2.5, 10, 6)
    elif name == "snap":
        p.save()
        p.setPen(QPen(col, 3))
        p.drawArc(QRectF(5, 4, 10, 10), 0, 180*16)
        for x in (5, 15):
            line(x, 9, x, 13)
            line(x, 14.5, x, 17)
        p.restore()
    elif name == "link":
        p.drawRect(QRectF(2, 3, 10, 5))
        p.drawRect(QRectF(2, 12, 10, 5))
        poly([(9, 7), (18, 11), (14, 12), (12, 16)], fill=True)
    elif name == "wrench":
        poly([(3, 2), (7, 6), (9, 4), (7, 2), (11, 4), (11, 8),
              (18, 15), (15, 18), (8, 11), (4, 11), (2, 7)], fill=True)
    elif name == "expand_view":
        for x, y, direction in ((17, 3, -1), (3, 17, 1)):
            line(x, y, x + 5 * direction, y)
            line(x, y, x, y - 5 * direction)
            line(x, y, x + 5 * direction, y - 5 * direction)
    elif name in ("speaker", "speaker_off"):
        poly([(2, 8), (5, 8), (10, 4), (10, 16), (5, 12), (2, 12)], fill=True)
        if name == "speaker_off":
            line(13, 8, 18, 13)
            line(13, 13, 18, 8)
        else:
            for r in (5, 8):
                p.drawArc(QRectF(9 - r, 10 - r, 2 * r, 2 * r), -43 * 16, 86 * 16)
    elif name == "export":
        p.drawRoundedRect(QRectF(3, 8, 14, 9), 1.5, 1.5)
        line(10, 2.5, 10, 12)
        poly([(10, 2), (7, 5.5), (13, 5.5)], fill=True)
    elif name == "folder":
        poly([(2, 5), (8, 5), (10, 7), (18, 7), (18, 16), (2, 16)])
    elif name == "folder_search":
        poly([(2, 5), (8, 5), (10, 7), (18, 7), (18, 12)])
        line(2, 5, 2, 16)
        line(2, 16, 9, 16)
        p.drawEllipse(QRectF(10, 10, 5.5, 5.5))
        line(15, 15, 18, 18)
    elif name == "folder_new":        # New Bin
        poly([(2, 5), (8, 5), (10, 7), (18, 7), (18, 16), (2, 16)])
        line(10, 9, 10, 14)
        line(7.5, 11.5, 12.5, 11.5)
    elif name == "folder_up":         # Navigate Up (out of a bin)
        poly([(2, 5), (8, 5), (10, 7), (18, 7), (18, 16), (2, 16)])
        line(10, 14.5, 10, 9.5)
        poly([(10, 8.5), (7.5, 11.5), (12.5, 11.5)], fill=True)
    elif name == "sort":              # Sort Icons
        line(3, 5, 11, 5)
        line(3, 10, 9, 10)
        line(3, 15, 7, 15)
        line(15, 4, 15, 15)
        poly([(15, 17), (12.5, 13.5), (17.5, 13.5)], fill=True)
    elif name == "new":
        p.drawRect(QRectF(4, 3, 12, 14))
        line(10, 7, 10, 13)
        line(7, 10, 13, 10)
    elif name == "trash":
        p.drawRect(QRectF(5, 6, 10, 11))
        line(3, 6, 17, 6)
        line(8, 3.5, 12, 3.5)
    elif name == "safe":
        p.drawRect(QRectF(2.5, 4, 15, 12))
        p.drawRect(QRectF(5, 6, 10, 8))
    elif name == "camera":
        p.drawRoundedRect(QRectF(2, 6, 16, 11), 2, 2)
        p.drawEllipse(QPointF(10, 11.5), 3.3, 3.3)
        line(7, 6, 8, 4)
        line(8, 4, 12, 4)
        line(12, 4, 13, 6)
    elif name == "list":
        for y in (5, 10, 15):
            line(3, y, 17, y)
    elif name == "menu":
        for y in (6, 10, 14):
            line(4, y, 16, y)
    elif name == "grid":
        for x in (3, 11):
            for y in (3, 11):
                p.drawRect(QRectF(x, y, 6, 6))
    elif name == "freeform":
        p.drawRect(QRectF(2.5, 3, 7, 5))
        p.drawRect(QRectF(11, 6, 6.5, 4.5))
        p.drawRect(QRectF(4.5, 12, 6, 4.5))
    elif name == "reset":
        p.drawArc(QRectF(4, 4, 12, 12), 90 * 16, 270 * 16)
        poly([(10, 1.5), (13.5, 4), (10, 6.5)], fill=True)
    elif name == "search":
        p.drawEllipse(QRectF(3.5, 3.5, 9, 9))
        line(11.2, 11.2, 16.5, 16.5)
    elif name == "home":
        path = QPainterPath()
        path.moveTo(2, 9)
        path.lineTo(8.5, 2.5)
        path.quadTo(10, 1, 11.5, 2.5)
        path.lineTo(18, 9)
        path.quadTo(20, 11.5, 16.8, 11.5)
        path.lineTo(16.8, 16.5)
        path.quadTo(16.8, 18.5, 14.8, 18.5)
        path.lineTo(12, 18.5)
        path.lineTo(12, 13)
        path.quadTo(10, 11, 8, 13)
        path.lineTo(8, 18.5)
        path.lineTo(5.2, 18.5)
        path.quadTo(3.2, 18.5, 3.2, 16.5)
        path.lineTo(3.2, 11.5)
        path.quadTo(0, 11.5, 2, 9)
        p.fillPath(path, col)
    elif name == "cc_track":
        p.drawRoundedRect(QRectF(1, 4, 18, 12), 2, 2)
        font = QFont("Segoe UI")
        font.setPixelSize(10)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(0, 0, 20, 19), Qt.AlignmentFlag.AlignCenter, "CC")
    elif name == "nest_mode":
        for y in (4, 9, 14):
            p.fillRect(QRectF(2, y, 6, 3), col)
        poly([(10, 3), (18, 10), (10, 17)], fill=True)
    elif name == "fx":
        f = QFont("Times New Roman")
        f.setPixelSize(15)
        f.setItalic(True)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, 20, 19), Qt.AlignmentFlag.AlignCenter, "fx")
    elif name == "plus":
        line(10, 4, 10, 16)
        line(4, 10, 16, 10)
    elif name == "import":
        p.drawRoundedRect(QRectF(3, 11, 14, 6), 1.5, 1.5)
        line(10, 2.5, 10, 12)
        poly([(10, 13), (7, 9.5), (13, 9.5)], fill=True)
    elif name in ("pin", "pin_on"):
        poly([(7, 3), (13, 3), (12, 9), (15, 12), (5, 12), (8, 9)], fill=(name == "pin_on"))
        line(10, 12, 10, 18)
    elif name == "eyedropper":
        poly([(12, 3.5), (16.5, 8), (14.5, 10), (10, 5.5)], fill=True)
        poly([(11, 7), (13, 9), (6, 16), (4, 16), (4, 14)])
    elif name == "preset":
        p.drawRoundedRect(QRectF(3.5, 4, 13, 12), 1.5, 1.5)
        line(6.5, 8, 13.5, 8)
        line(6.5, 11, 13.5, 11)
        line(6.5, 14, 10.5, 14)
    elif name == "fullscreen":
        for x0, y0, dx, dy in ((3, 3, 1, 1), (17, 3, -1, 1), (3, 17, 1, -1), (17, 17, -1, -1)):
            line(x0, y0 + 5 * dy, x0, y0)
            line(x0, y0, x0 + 5 * dx, y0)
    elif name == "dots":
        for y in (5, 10, 15):
            p.setBrush(col)
            p.drawEllipse(QPointF(10, y), 1.3, 1.3)
        p.setBrush(Qt.BrushStyle.NoBrush)
    p.end()
    return pm
