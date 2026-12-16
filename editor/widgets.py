"""Small shared widgets: collapsible sections and value labels."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (QAbstractSpinBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLayout, QSizePolicy,
                             QVBoxLayout, QWidget)

from . import theme


class _Chevron(QWidget):
    def __init__(self):
        super().__init__()
        self.open = True
        self.setFixedSize(14, 14)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#bdbdbd"), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if self.open:
            pts = [QPointF(3.5, 5.5), QPointF(7, 9), QPointF(10.5, 5.5)]
        else:
            pts = [QPointF(5.5, 3.5), QPointF(9, 7), QPointF(5.5, 10.5)]
        p.drawPolyline(QPolygonF(pts))
        p.end()


class _Header(QWidget):
    clicked = pyqtSignal()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class Section(QWidget):
    """Collapsible section: chevron + title (+ optional fx badge) + optional widgets on the right.

    Put content into `section.body` (a QVBoxLayout) or pass `layout=` to use e.g. a QGridLayout.
    Collapsed state is remembered per `key` for the whole session, so panels that rebuild keep it.
    """
    _collapsed: dict[str, bool] = {}

    def __init__(self, title: str, key: str | None = None, fx: bool = False, right: list | None = None,
                 layout: QLayout | None = None, level: int = 0):
        super().__init__()
        self.key = key or title
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = _Header()
        self.header.setObjectName("SectionHeader")
        self.header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(6 + 12 * level, 5, 6, 5)
        hl.setSpacing(6)
        self.chev = _Chevron()
        hl.addWidget(self.chev)
        if fx:
            badge = QLabel("fx")
            badge.setStyleSheet("color:#cfcfcf; font-family:'Times New Roman'; font-style:italic; "
                                "font-weight:bold; font-size:14px;")
            hl.addWidget(badge)
        lab = QLabel(title)
        lab.setObjectName("SectionTitle" if level == 0 else "")
        hl.addWidget(lab)
        hl.addStretch(1)
        for w in right or []:
            hl.addWidget(w)
        outer.addWidget(self.header)
        self.content = QWidget()
        self.content.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.body = layout if layout is not None else QVBoxLayout()
        self.body.setContentsMargins(14 + 12 * level, 4, 8, 8)
        self.content.setLayout(self.body)
        outer.addWidget(self.content)
        self.header.clicked.connect(self.toggle)
        self.set_open(not Section._collapsed.get(self.key, False))

    def set_open(self, on: bool):
        self.chev.open = on
        self.chev.update()
        self.content.setVisible(on)
        Section._collapsed[self.key] = not on

    def toggle(self):
        self.set_open(self.content.isHidden())


def value_label(text: str = "0", width: int = 48) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("Value")
    lab.setFixedWidth(width)
    lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return lab


def gradient_slider_style(left: str, right: str) -> str:
    """Slider whose groove is a colour ramp (Temperature / Tint style)."""
    return (f"QSlider::groove:horizontal {{ height: 3px; border-radius: 1px; background: qlineargradient("
            f"x1:0, y1:0, x2:1, y2:0, stop:0 {left}, stop:0.5 #7a7a7a, stop:1 {right}); }}"
            f"QSlider::sub-page:horizontal {{ background: transparent; }}")


def sub_label(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setStyleSheet(f"color:{theme.TEXT_BRIGHT}; font-weight:600; padding-top:4px;")
    return lab


class ScrubSpin(QDoubleSpinBox):
    """Numeric field you can drag left/right to change (Premiere-style "scrubby" value).

    Drag: one step per pixel (Shift ×10, Ctrl ×0.1). A click without dragging starts typing.
    The mouse wheel only changes the value while the field is being edited, so panels still scroll.
    """
    scrubStarted = pyqtSignal()
    scrubFinished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Value")
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._press_x = None
        self._v0 = 0.0
        self.scrubbing = False
        self.editing = False
        le = self.lineEdit()
        le.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        le.installEventFilter(self)
        le.setCursor(Qt.CursorShape.SizeHorCursor)

    def eventFilter(self, obj, e):
        if obj is not self.lineEdit():
            return False
        t = e.type()
        if t == QEvent.Type.FocusIn:
            if e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
                self._start_editing()
        elif t == QEvent.Type.FocusOut:
            self.editing = False
            obj.setCursor(Qt.CursorShape.SizeHorCursor)
        elif self.editing:
            return False                      # typing: normal text-field behaviour
        elif t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            self._press_x = e.globalPosition().x()
            self._v0 = self.value()
            self.scrubbing = False
            return True
        elif t == QEvent.Type.MouseMove and self._press_x is not None:
            dx = e.globalPosition().x() - self._press_x
            if not self.scrubbing and abs(dx) >= 3:
                self.scrubbing = True
                self.scrubStarted.emit()
            if self.scrubbing:
                mods = e.modifiers()
                mult = 10.0 if mods & Qt.KeyboardModifier.ShiftModifier else \
                    0.1 if mods & Qt.KeyboardModifier.ControlModifier else 1.0
                self.setValue(self._v0 + round(dx) * self.singleStep() * mult)
            return True
        elif t == QEvent.Type.MouseButtonRelease and self._press_x is not None:
            self._press_x = None
            if self.scrubbing:
                self.scrubbing = False
                self.scrubFinished.emit()
            else:
                self._start_editing()
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                self.selectAll()
            return True
        return False

    def _start_editing(self):
        self.editing = True
        self.lineEdit().setCursor(Qt.CursorShape.IBeamCursor)

    def wheelEvent(self, e):
        if self.editing:
            super().wheelEvent(e)
        else:
            e.ignore()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            super().keyPressEvent(e)
            self.editing = False
            self.clearFocus()
            return
        super().keyPressEvent(e)
