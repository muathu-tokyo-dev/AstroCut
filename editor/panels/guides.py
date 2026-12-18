"""Rulers and guides of the Program monitor, like Premiere Pro (wrench menu: Show Rulers, Show Guides, Lock Guides,
Add Guide…, Clear Guides). Guides are lines at a position in sequence pixels, kept with the sequence (its
settings "guides", undoable). Drag from a ruler to make one, drag a guide to move it, drag it off the picture to remove it.
They are drawn over the monitor only: never rendered, never exported."""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout)

from ..recent import settings

RULER = 16                 # ruler thickness, px
GRAB = 4                   # how close the pointer has to be to pick a guide up, px
COLOR = QColor(0, 200, 255)


class Guides:
    def __init__(self, view):
        self.view = view
        st = settings()
        self.show_rulers = st.value("program/rulers", False, type=bool)
        self.show_guides = st.value("program/guides", True, type=bool)
        self.locked = st.value("program/guidesLocked", False, type=bool)
        self.drag = None           # {"o": "h"|"v", "i": index or None (new), "pos": sequence px}

    # ------------------------------------------------ model
    def _session(self):
        return self.view.monitor.session

    def items(self) -> list[dict]:
        pr = self._session().project
        return [] if pr.no_seq else [dict(g) for g in pr.settings.get("guides", [])]

    def _store(self, guides, label):
        s = self._session()
        pr = s.project
        if pr.no_seq:
            return
        pr.settings["guides"] = [dict(g) for g in guides]
        s.commit(label=label)
        self.view.update()

    def add(self, orientation: str, pos: float):
        """A guide: orientation "h" (a horizontal line at y = pos) or "v" (vertical, x = pos), sequence px."""
        self._store(self.items() + [{"o": orientation, "pos": float(pos)}], "Add Guide")

    def clear(self):
        if self.items():
            self._store([], "Clear Guides")

    def set_option(self, key, on):
        setattr(self, key, on)
        settings().setValue({"show_rulers": "program/rulers", "show_guides": "program/guides",
                             "locked": "program/guidesLocked"}[key], on)
        self.view.update()

    # ------------------------------------------------ geometry
    def _size(self):
        pr = self._session().project
        return max(1, pr.width), max(1, pr.height)

    def to_view(self, g, r: QRectF) -> float:
        W, H = self._size()
        return r.y() + g["pos"] / H * r.height() if g["o"] == "h" else r.x() + g["pos"] / W * r.width()

    def to_seq(self, o, pt: QPointF, r: QRectF) -> float:
        W, H = self._size()
        if o == "h":
            return (pt.y() - r.y()) / max(1e-6, r.height()) * H
        return (pt.x() - r.x()) / max(1e-6, r.width()) * W

    def hit(self, pt: QPointF, r: QRectF):
        """Index of the guide under the pointer, or None."""
        if not self.show_guides or self.locked:
            return None
        best = None
        for i, g in enumerate(self.items()):
            d = abs((pt.y() if g["o"] == "h" else pt.x()) - self.to_view(g, r))
            if d <= GRAB and (best is None or d < best[0]):
                best = (d, i)
        return None if best is None else best[1]

    # ------------------------------------------------ mouse (the view calls these first; True = handled)
    def press(self, e, r: QRectF) -> bool:
        if e.button() != Qt.MouseButton.LeftButton:
            return False
        pt = e.position()
        if self.show_rulers and not self.locked and (pt.y() < RULER or pt.x() < RULER):
            o = "h" if pt.y() < RULER else "v"
            self.drag = {"o": o, "i": None, "pos": self.to_seq(o, pt, r)}
            return True
        i = self.hit(pt, r)
        if i is not None:
            g = self.items()[i]
            self.drag = {"o": g["o"], "i": i, "pos": g["pos"]}
            return True
        return False

    def move(self, e, r: QRectF) -> bool:
        if self.drag is None:
            if self.hit(e.position(), r) is not None:
                o = self.items()[self.hit(e.position(), r)]["o"]
                self.view.setCursor(Qt.CursorShape.SplitVCursor if o == "h" else Qt.CursorShape.SplitHCursor)
            return False
        self.drag["pos"] = self.to_seq(self.drag["o"], e.position(), r)
        self.view.update()
        return True

    def release(self, e, r: QRectF) -> bool:
        if self.drag is None:
            return False
        d, self.drag = self.drag, None
        W, H = self._size()
        limit = H if d["o"] == "h" else W
        gone = not 0 <= d["pos"] <= limit
        guides = self.items()
        if d["i"] is None:
            if not gone:
                self.add(d["o"], round(d["pos"]))
        elif gone:
            del guides[d["i"]]
            self._store(guides, "Remove Guide")
        else:
            guides[d["i"]] = {"o": d["o"], "pos": float(round(d["pos"]))}
            self._store(guides, "Move Guide")
        self.view.unsetCursor()
        self.view.update()
        return True

    # ------------------------------------------------ drawing
    def paint(self, p: QPainter, r: QRectF):
        guides = self.items()
        if self.drag is not None:
            g = {"o": self.drag["o"], "pos": self.drag["pos"]}
            guides = [x for i, x in enumerate(guides) if i != self.drag["i"]] + [g]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.show_guides or self.drag is not None:
            p.setPen(QPen(COLOR, 1))
            for g in guides:
                v = self.to_view(g, r)
                if g["o"] == "h":
                    p.drawLine(QPointF(r.left(), v), QPointF(r.right(), v))
                else:
                    p.drawLine(QPointF(v, r.top()), QPointF(v, r.bottom()))
        if self.show_rulers:
            self._rulers(p, r)
        p.restore()

    def _rulers(self, p: QPainter, r: QRectF):
        view = self.view
        W, H = self._size()
        p.fillRect(QRectF(0, 0, view.width(), RULER), QColor(32, 32, 32))
        p.fillRect(QRectF(0, 0, RULER, view.height()), QColor(32, 32, 32))
        scale = r.width() / W                                  # view px per sequence px
        step = next((s for s in (10, 20, 50, 100, 200, 500, 1000, 2000) if s * scale >= 48), 5000)
        f = QFont(view.font())
        f.setPixelSize(9)
        p.setFont(f)
        p.setPen(QColor(150, 150, 150))
        for axis, size, origin, length in (("x", W, r.x(), r.width()), ("y", H, r.y(), r.height())):
            k = -int(origin / (step * scale)) - 1
            while True:
                v = k * step
                pos = origin + v * scale
                if pos > (view.width() if axis == "x" else view.height()):
                    break
                if pos >= RULER:
                    for sub in range(1, 5):                 # minor ticks
                        q = pos + sub * step * scale / 5
                        if axis == "x":
                            p.drawLine(QPointF(q, RULER - 3), QPointF(q, RULER))
                        else:
                            p.drawLine(QPointF(RULER - 3, q), QPointF(RULER, q))
                    if axis == "x":
                        p.drawLine(QPointF(pos, 0), QPointF(pos, RULER))
                        p.drawText(QPointF(pos + 2, 9), str(v))
                    else:
                        p.drawLine(QPointF(0, pos), QPointF(RULER, pos))
                        p.save()
                        p.translate(9, pos + 2)
                        p.rotate(90)
                        p.drawText(QPointF(0, 0), str(v))
                        p.restore()
                k += 1


class AddGuideDialog(QDialog):
    """Add Guide…: orientation and position (pixels or percent of the frame)."""

    def __init__(self, width, height, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Guide")
        self.W, self.H = width, height
        f = QFormLayout(self)
        self.orientation = QComboBox()
        self.orientation.addItem("Horizontal", "h")
        self.orientation.addItem("Vertical", "v")
        self.units = QComboBox()
        self.units.addItem("px", "px")
        self.units.addItem("%", "%")
        self.position = QDoubleSpinBox()
        self.position.setDecimals(1)
        self.position.setRange(0, 100000)
        self.position.setValue(height / 2)
        f.addRow("Orientation:", self.orientation)
        f.addRow("Position:", self.position)
        f.addRow("Units:", self.units)
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        f.addRow(b)

    def value(self):
        o = self.orientation.currentData()
        size = self.H if o == "h" else self.W
        v = self.position.value()
        return o, (v / 100 * size if self.units.currentData() == "%" else v)
