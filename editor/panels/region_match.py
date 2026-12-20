"""Interactive sample rectangles. All trial grades live on a private project snapshot."""
from PyQt6.QtCore import Qt, QRectF, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QImage, QPen
from PyQt6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QSlider,
                             QPushButton, QCheckBox)
from ..model import Project
from ..color import region_grade
from ..render import Renderer, image_view

FULL = (0., 0., 1., 1.)


class Region(QWidget):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(250, 180)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.box = FULL
        self.start = None

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#101010"))
        w, h = self.image.width(), self.image.height()
        k = min(self.width()/w, self.height()/h)
        x, y = (self.width()-k*w)/2, (self.height()-k*h)/2
        self.area = QRectF(x, y, w*k, h*k)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(self.area, self.image)
        a, b, c, d = self.box
        p.setPen(QPen(QColor("#65bdff"), 2))
        p.drawRect(QRectF(x+w*k*a, y+h*k*b, w*k*(c-a), h*k*(d-b)))

    def point(self, event):
        r = self.area
        return tuple(max(0., min(1., v)) for v in ((event.position().x()-r.x())/r.width(),
                                                  (event.position().y()-r.y())/r.height()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = self.point(event)

    def mouseMoveEvent(self, event):
        if self.start is not None:
            a, b = self.start
            c, d = self.point(event)
            self.box = min(a, c), min(b, d), max(a, c), max(b, d)
            self.update()

    def mouseReleaseEvent(self, event):
        if self.start is not None:
            self.mouseMoveEvent(event)
            self.start = None
            self.changed.emit()


class MatchDialog(QDialog):
    def __init__(self, session, target, ref_time, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Color Match")
        self.resize(1060, 600)
        self.s, self.source, self.t = session, session.project, session.playhead
        self.pr = Project.from_dict(self.source.to_dict())
        self.clip = self.pr.clip(target.id)
        self.original = self.clip.lumetri
        for track in self.pr.tracks_of("caption"):
            track.hidden = True
        self.rend = Renderer(export=True)
        self.ref, self.cur = Region(), Region()
        self.ref.image = self.frame(ref_time)
        self.before = self.cur.image = self.frame(self.t)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Drag a sample area on each frame. Full-resolution SDR · Rec. 709 luma · "
                                "Captions, transparent pixels and clipped highlights excluded from sampling."))
        images = QHBoxLayout()
        layout.addLayout(images, 1)
        for title, widget in (("Reference", self.ref), ("Current", self.cur)):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            column.addWidget(widget, 1)
            images.addLayout(column, 1)
            widget.changed.connect(self.refresh)
        self.info = QLabel()
        layout.addWidget(self.info)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.mode = QComboBox()
        self.mode.addItems(["Percentiles and neutrals", "Legacy mean and deviation"])
        self.amount = QSlider(Qt.Orientation.Horizontal)
        self.amount.setRange(0, 100)
        self.amount.setValue(100)
        self.preview = QCheckBox("Preview")
        self.preview.setChecked(True)
        self.value = QLabel()
        self.apply = QPushButton("Apply Match")
        self.apply.setObjectName("Primary")
        reset, cancel = QPushButton("Reset"), QPushButton("Cancel")
        for widget in (self.mode, QLabel("Amount"), self.amount, self.value, self.preview, reset, cancel, self.apply):
            row.addWidget(widget)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.preview.toggled.connect(self.refresh)
        self.amount.setTracking(False)
        self.amount.valueChanged.connect(self.refresh)
        reset.clicked.connect(self.reset)
        cancel.clicked.connect(self.reject)
        self.apply.clicked.connect(self.accept)
        self.refresh()

    def frame(self, t):
        img, _ = self.rend.render(self.pr, t, self.pr.width, self.pr.height, transparent=True)
        return img.convertToFormat(QImage.Format.Format_ARGB32).copy()

    def reset(self):
        self.cur.box = self.ref.box = FULL
        self.mode.setCurrentIndex(0)
        self.amount.setValue(100)
        self.preview.setChecked(True)
        self.refresh()

    def refresh(self):
        self.value.setText(f"{self.amount.value()}%")
        self.cur.image = self.before
        self.clip.lumetri = self.original
        try:
            self.clip.lumetri = region_grade(image_view(self.before), image_view(self.ref.image),
                                             self.cur.box, self.ref.box, self.original, self.amount.value(),
                                             self.mode.currentIndex() == 1)
            if self.preview.isChecked() and self.amount.value():
                self.cur.image = self.frame(self.t)
            self.info.setText("Preview only. Apply Match updates the selected clip’s RGB curves.")
            self.apply.setEnabled(True)
        except ValueError as exc:
            self.info.setText(str(exc))
            self.apply.setEnabled(False)
        self.cur.update()
        self.ref.update()

    def accept(self):
        self.refresh()
        c = self.s.project.clip(self.clip.id)
        if (not self.apply.isEnabled() or not c or self.s.project is not self.source or
                c.lumetri != self.original or self.s.track_locked(c.track_id)):
            return
        if c.lumetri != self.clip.lumetri:
            c.lumetri = self.clip.lumetri
            self.s.commit(label="Color Match", audio=False)
        super().accept()

    def done(self, result):
        self.rend.clear()
        super().done(result)
