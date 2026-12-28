"""Shared controls for the two preview monitors."""
import math
import time

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPolygonF
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMenu, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .. import theme
from ..recent import settings
from ..timeline import ZoomScrollBar
from ..timecode import FrameClock, formats


class Timecode(QLabel):
    formatChanged = pyqtSignal(str)

    def __init__(self, ruler):
        super().__init__("00:00:00:00")
        self.ruler = ruler
        self.clock = FrameClock(30)
        self.setObjectName("Timecode")
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("Click to enter timecode (HH:MM:SS:FF or 0120), +/- frames, drag to scrub • Ctrl-click to cycle formats • Right-click to choose")
        self.origin = None
        self.field = QLineEdit(self)
        self.field.setMaxLength(15)
        self.field.hide()
        self.field.setStyleSheet("font: 15px Consolas; padding: 0; border: 1px solid #52a9ff;")
        self.field.installEventFilter(self)
        self.field.returnPressed.connect(self.apply)

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.ShortcutOverride:
            e.accept()
            return True
        if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
            obj.hide()
            self.ruler.parentWidget().setFocus()
            return True
        if e.type() == QEvent.Type.FocusOut:
            obj.hide()
        return super().eventFilter(obj, e)

    def apply(self):
        text = self.field.text().strip()
        try:
            t = self.clock.seek(text, self.ruler.value)
        except ValueError:
            self.field.selectAll()
            return
        self.field.hide()
        self.ruler.parentWidget().setFocus()
        self.ruler.seek.emit(min(self.ruler.duration, max(0., t)))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                modes = formats(self.clock.rate)
                i = modes.index(self.clock.mode) if self.clock.mode in modes else -1
                self.formatChanged.emit(modes[(i + 1) % len(modes)])
                return
            self.origin = e.globalPosition().x(), self.ruler.value
            self.dragged = False

    def contextMenuEvent(self, e):
        menu = QMenu(self)
        for mode in formats(self.clock.rate):
            a = menu.addAction(mode)
            a.setCheckable(True)
            a.setChecked(mode == self.clock.mode)
            a.triggered.connect(lambda _, m=mode: self.formatChanged.emit(m))
        menu.exec(e.globalPos())

    def display(self, clock, t):
        self.clock = clock
        self.setText(clock.show(t))

    def mouseMoveEvent(self, e):
        if self.origin:
            dx = e.globalPosition().x() - self.origin[0]
            if abs(dx) >= 3 or self.dragged:
                self.dragged = True
                self.ruler.drag = "seek"
                t = self.origin[1] + round(dx) / self.ruler.fps
                self.ruler.seek.emit(min(self.ruler.duration, max(0., t)))

    def mouseReleaseEvent(self, e):
        if self.origin and not self.dragged:
            self.field.setGeometry(self.rect())
            self.field.setText(self.text())
            self.field.show()
            self.field.setFocus()
            self.field.selectAll()
        if self.origin and self.dragged:
            self.ruler.drag = None
            self.ruler.released.emit()
        self.origin = None


class Scrubber(QWidget):
    released = pyqtSignal()
    seek = pyqtSignal(float)
    marks = pyqtSignal(float, float)

    def __init__(self):
        super().__init__()
        self.duration = self.value = 0.
        self.fps = 30
        self.in_pt = self.out_pt = -1.
        self.markers = []
        self.drag = None
        self.setFixedHeight(23)
        self.setMouseTracking(True)
        self.setToolTip("Drag to scrub • Drag the lower brackets to trim In/Out • Right-click for range options")
        self.bar = ZoomScrollBar()
        self.bar.rangeChanged.connect(self.window_range)
        self.bar.fitRequested.connect(self.fit)
        self.bar.setToolTip("Drag either end to zoom, drag the center to scroll, double-click to fit")

    def window_range(self, start, end):
        total = max(self.duration, .001)
        span = min(total, max(1 / self.fps, min(total, end) - start))
        start = max(0., min(total - span, start))
        self.bar.set_view(total, start, start + span)
        self.update()

    def fit(self):
        self.window_range(0., self.duration)

    def set_state(self, duration, value, in_pt=-1., out_pt=-1., markers=(), fps=30):
        self.fps = max(1., fps or 30)
        self.markers = markers
        if self.drag not in ("in", "out") or duration != self.duration:
            self.in_pt, self.out_pt = in_pt, out_pt
        if duration != self.duration:
            self.drag = None
            self.duration = duration
            self.fit()
        elif value != self.value and not self.bar.start <= value <= self.bar.end:
            half = (self.bar.end - self.bar.start) / 2
            left = min(self.duration - 2 * half, value - half)
            self.window_range(left, left + 2 * half)
        self.value = value
        self.update()

    def _x(self, t):
        return 8 + (self.width() - 16) * (t - self.bar.start) / (self.bar.end - self.bar.start)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.PANEL))
        w = self.width()
        p.fillRect(8, 20, w - 16, 1, QColor("#696969"))
        if self.duration <= 0:
            return
        a, b = self.bar.start, self.bar.end
        unit = (b - a) * 10 / max(1, w - 16)
        base = 10 ** math.floor(math.log10(unit))
        tick = next(k * base for k in (1, 2, 5, 10) if k * base >= unit or k == 10)
        for i in range(math.ceil(a / tick), math.floor(b / tick) + 1):
            h = 9 if i % 5 == 0 else 4
            p.fillRect(round(self._x(i * tick)), 20 - h, 1, h, QColor("#898989"))
        if self.in_pt >= 0 or self.out_pt >= 0:
            left = self._x(max(a, self.in_pt))
            right = self._x(min(b, self.out_pt) if self.out_pt >= 0 else b)
            if right > left:
                p.fillRect(QRectF(left, 10, right-left, 11), QColor(158, 173, 189, 105))
            for t, d in ((self.in_pt, 1), (self.out_pt, -1)):
                if a <= t <= b:
                    x = round(self._x(t))
                    p.fillRect(x, 10, 2, 11, QColor("#efefef"))
                    p.fillRect(x if d == 1 else x-5, 19, 7, 2, QColor("#efefef"))
        p.setPen(Qt.PenStyle.NoPen)
        for m in self.markers:
            if a <= m["t"] <= b:
                x = self._x(m["t"])
                p.setBrush(QColor(m.get("color") or "#70bd64"))
                p.drawPolygon(QPolygonF([QPointF(x+i, j) for i, j in ((-4,1),(4,1),(4,6),(0,10),(-4,6))]))
        if a <= self.value <= b:
            x = round(self._x(self.value))
            color = QColor(theme.PLAYHEAD)
            p.setBrush(color)
            p.drawPolygon(QPolygonF([QPointF(x+i, j) for i, j in ((-6,1),(6,1),(6,7),(0,13),(-6,7))]))
            p.fillRect(x, 10, 1, 13, color)

    def hit(self, pos):
        if pos.y() >= 10:
            hits = [(abs(pos.x() - self._x(t)), name) for name, t in (("in", self.in_pt), ("out", self.out_pt))
                    if t >= 0 and abs(pos.x() - self._x(t)) <= 6]
            if hits:
                return min(hits)[1]
        return "seek"

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.duration:
            self.drag = self.hit(e.position())
            self.initial = self.in_pt, self.out_pt
            if self.drag == "seek":
                self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if not self.drag:
            self.setCursor(Qt.CursorShape.PointingHandCursor if self.hit(e.position()) == "seek"
                           else Qt.CursorShape.SizeHorCursor)
            return
        t = self.bar.start + (e.position().x()-8) / max(1, self.width()-16) * (self.bar.end-self.bar.start)
        t = min(self.duration, max(0., round(t*self.fps) / self.fps))
        if self.drag == "seek":
            self.seek.emit(t)
        elif self.drag == "in":
            end = self.out_pt if self.out_pt >= 0 else self.duration
            self.in_pt = max(0., min(t, end - 1/self.fps))
        else:
            self.out_pt = min(self.duration, max(t, max(0., self.in_pt) + 1/self.fps))
        self.update()

    def mouseReleaseEvent(self, e):
        if self.drag in ("in", "out") and self.initial != (self.in_pt, self.out_pt):
            self.marks.emit(self.in_pt, self.out_pt)
        seek = self.drag == "seek"
        self.drag = None
        if seek:
            self.released.emit()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.addAction("Go to In", lambda: self.seek.emit(max(0., self.in_pt)))
        m.addAction("Go to Out", lambda: self.seek.emit(self.out_pt if self.out_pt >= 0 else self.duration))
        m.addSeparator()
        m.addAction("Clear In", lambda: self.marks.emit(-1., self.out_pt))
        m.addAction("Clear Out", lambda: self.marks.emit(self.in_pt, -1.))
        m.addAction("Clear In and Out", lambda: self.marks.emit(-1., -1.))
        m.addAction("Zoom to Fit", self.fit)
        m.exec(e.globalPos())
        m.deleteLater()


def range_duration(duration, start, end):
    return max(0., (end if end >= 0 else duration) - max(0., start))


class Transport(QWidget):
    """Keep buttons alive across layout changes, including hidden toggle states."""
    def __init__(self, key, buttons, groups):
        super().__init__()
        self.key = "monitors/" + key
        self.buttons, self.groups = buttons, groups
        self.setFixedHeight(37)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for btn in buttons.values():
            btn.setParent(self)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plus = QToolButton(self)
        self.plus.setText("+")
        self.plus.setToolTip("Button Editor")
        self.plus.setStyleSheet("font-size:20px; color:#ccc; padding:0;")
        self.plus.clicked.connect(self.edit)
        self.more = QToolButton(self)
        self.more.setText("»")
        self.more.setToolTip("More controls")
        self.more.clicked.connect(self.overflow)
        order = settings().value(self.key, "", type=str).split(",")
        self.order = list(dict.fromkeys(k for k in order if k in buttons)) or list(buttons)

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self):
        width = self.width()
        self.plus.setGeometry(width - 29, 3, 26, 28)
        self.more.setGeometry(width - 56, 3, 26, 28)
        def place(keys):
            positions = {}
            x, prev = 0, None
            for key in self.order:
                if key not in keys:
                    continue
                if prev is not None and self.groups[prev] != self.groups[key]:
                    x += 8
                positions[key] = x
                x += self.buttons[key].width()+1
                prev = key
            return positions, x

        positions, used = place(self.buttons)
        overflow = used > width-34
        self.more.setVisible(overflow)
        if overflow:
            # Select by importance, then lay out in the user's original order.
            positions, used = {}, 0
            for key in dict.fromkeys(["play", "step_back", "step_fwd", "in", "out", *self.order]):
                if key in self.order:
                    trial, length = place(set(positions) | {key})
                    if length <= width-60:
                        positions, used = trial, length
        start = max(3, min((width-used)//2, width-(57 if overflow else 31)-used))
        self.hidden_keys = [key for key in self.order if key not in positions]
        for key, btn in self.buttons.items():
            btn.setVisible(key in positions)
            if key in positions:
                btn.move(start+positions[key], 2)

    def overflow(self):
        menu = QMenu(self)
        for k in self.hidden_keys:
            b = self.buttons[k]
            a = menu.addAction(b.icon(), b.toolTip(), b.click)
            a.setEnabled(b.isEnabled())
            a.setCheckable(b.isCheckable())
            a.setChecked(b.isChecked())
        menu.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))
        menu.deleteLater()

    def edit(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Button Editor")
        dlg.resize(440, 470)
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel("Check buttons to show them. Drag to change their order."))
        items = QListWidget()
        items.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        layout.addWidget(items)

        def populate(order):
            items.clear()
            for k in order + [k for k in self.buttons if k not in order]:
                b = self.buttons[k]
                item = QListWidgetItem(b.icon(), b.toolTip().split(" — ")[0], items)
                item.setData(Qt.ItemDataRole.UserRole, k)
                item.setCheckState(Qt.CheckState.Checked if k in order else Qt.CheckState.Unchecked)

        populate(self.order)
        flags = QDialogButtonBox.StandardButton
        actions = QDialogButtonBox(flags.Ok | flags.Cancel | flags.RestoreDefaults)
        actions.button(flags.RestoreDefaults).clicked.connect(lambda: populate(list(self.buttons)))
        actions.accepted.connect(dlg.accept)
        actions.rejected.connect(dlg.reject)
        layout.addWidget(actions)
        if dlg.exec():
            order = [items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(items.count())
                     if items.item(i).checkState() == Qt.CheckState.Checked]
            self.order = order or list(self.buttons)
            settings().setValue(self.key, ",".join(self.order))
            self.arrange()
        dlg.deleteLater()


class AdaptivePlayback:
    """Session-local quality. Measure forward real-time playback only."""

    def __init__(self):
        self.enabled = False
        self.reset(0)

    def reset(self, ceiling, reason="Manual setting"):
        self.level = self.ceiling = ceiling
        self.reason = reason
        self.start = self.last = self.index = None
        self.busy = self.stable = self.skipped = 0
        self.pressure = self.slow = self.observed = 0
        self.hold_until = 0.
        self.last_raise = None
        self.recovery_windows = 5

    def sample(self, now, index, *, gpu=None, fps=0., submission_ms=0.):
        if not self.enabled:
            return
        if self.last is not None and (now < self.last or now-self.last > .5 or index < self.index):
            self.reset(self.ceiling, "Discontinuous clock")
        if self.start is None:
            self.start = now
            self.first = index
        else:
            self.skipped += max(0, index-self.index-1)
        self.last, self.index = now, index
        if gpu is not None:
            if gpu.settle_until > time.monotonic():
                self.hold_until = now+2.
            self.observed += 1
            self.slow += int(fps > 0 and submission_ms*fps > 900)
            self.pressure += int(gpu.pressure)
        if now-self.start < 1.:
            return
        if index == self.first:
            self.reset(self.ceiling, "No frame progress")
            return
        self.first = index
        pressured = self.observed >= 3 and self.pressure*2 >= self.observed
        saturated = self.observed >= 3 and self.slow*3 >= self.observed
        self.slow = self.pressure = self.observed = 0
        self.busy = self.busy+1 if self.skipped >= 2 or saturated else 0
        self.stable = self.stable+1 if not (self.skipped or saturated or pressured) else 0
        if now < self.hold_until and not pressured:
            self.busy = self.stable = 0
        elif pressured or self.busy >= 2:
            # A clean half-size preview cannot predict the cost at full size.
            # Back off only when a recent recovery attempt promptly overloaded
            # the same GPU again. A seek or a new playback resets the delay.
            if gpu is not None and self.last_raise is not None and now-self.last_raise <= 3.5:
                self.recovery_windows = min(40, self.recovery_windows*4)
            else:
                self.recovery_windows = 5
            self.last_raise = None
            self.level = min(3, self.level+1)
            self.reason = ("GPU memory pressure" if pressured else
                           "GPU submissions near deadline" if saturated else "Dropped frames for two seconds")
            self.busy = 0
            if gpu is not None:
                self.hold_until = now+2.
        elif self.stable >= self.recovery_windows:
            if self.level > self.ceiling:
                self.last_raise = now
            self.level = max(self.ceiling, self.level-1)
            self.reason = ("Stable for five seconds" if self.recovery_windows == 5 else
                           f"Stable for {self.recovery_windows} seconds")
            self.stable = 0
        self.start, self.skipped = now, 0


class DroppedFrames(QToolButton):
    """Premiere's dropped frame indicator: a small light under the monitor, green while playback keeps up, yellow
    once frames were skipped; the tooltip gives the count. It starts again with each playback (or a click)."""

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("DroppedFrames")
        self.setFixedSize(16, 16)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoRaise(True)
        self.count = 0
        self.last = None
        self.clicked.connect(self.reset)
        self.setVisible(settings().value(f"{key}/droppedIndicator", False, type=bool))
        self._show()

    def set_enabled(self, on: bool):
        settings().setValue(f"{self.key}/droppedIndicator", bool(on))
        self.setVisible(bool(on))

    def enabled(self) -> bool:
        return settings().value(f"{self.key}/droppedIndicator", False, type=bool)

    def reset(self):
        self.count = 0
        self.last = None
        self._show()

    def missed(self):
        self.count += 1
        self._show()

    def frame(self, index: int, direction: int = 1):
        """A playback tick showing frame ``index``: frames jumped over since the last tick are dropped ones."""
        if self.last is not None:
            gap = (index - self.last) * (1 if direction >= 0 else -1) - 1
            if gap > 0:
                self.count += gap
                self._show()
        self.last = index

    def _show(self):
        self.setToolTip(f"Dropped Frames: {self.count} · click to reset")
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QColor(20, 20, 20))
        p.setBrush(QColor(235, 190, 40) if self.count else QColor(70, 190, 90))
        p.drawEllipse(QRectF(3, 3, 10, 10))
        p.end()
