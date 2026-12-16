"""Sequence > Sequence Settings: name, frame size and frame rate of one sequence."""
from __future__ import annotations

from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                             QLineEdit, QSpinBox, QWidget)

FRAME_PRESETS = [("1080p HD (1920×1080)", 1920, 1080), ("720p HD (1280×720)", 1280, 720),
                 ("4K UHD (3840×2160)", 3840, 2160), ("Vertical 9:16 (1080×1920)", 1080, 1920),
                 ("Square (1080×1080)", 1080, 1080), ("Vertical 4:5 (1080×1350)", 1080, 1350),
                 ("Cinema 2.39:1 (1920×804)", 1920, 804)]
FRAME_RATES = (24, 25, 30, 50, 60)
CUSTOM = "Custom"


class SequenceSettingsDialog(QDialog):
    def __init__(self, parent, name: str, width: int, height: int, fps: int):
        super().__init__(parent)
        self.setWindowTitle("Sequence Settings")
        f = QFormLayout(self)
        self.name = QLineEdit(name)
        f.addRow("Sequence Name", self.name)
        self.preset = QComboBox()
        for n, w, h in FRAME_PRESETS:
            self.preset.addItem(n, (w, h))
        self.preset.addItem(CUSTOM, None)
        f.addRow("Frame Size", self.preset)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        self.w = QSpinBox()
        self.h = QSpinBox()
        for sb in (self.w, self.h):
            sb.setRange(16, 8192)
            sb.setSingleStep(2)
        self.w.setValue(width)
        self.h.setValue(height)
        rl.addWidget(QLabel("Horizontal"))
        rl.addWidget(self.w)
        rl.addWidget(QLabel("Vertical"))
        rl.addWidget(self.h)
        self.aspect = QLabel()
        rl.addWidget(self.aspect)
        f.addRow("", row)
        self.fps = QComboBox()
        for v in FRAME_RATES:
            self.fps.addItem(f"{v} frames/second", v)
        if self.fps.findData(fps) < 0:
            self.fps.addItem(f"{fps} frames/second", fps)
        self.fps.setCurrentIndex(self.fps.findData(fps))
        f.addRow("Timebase", self.fps)
        note = QLabel("Clips keep their relative position and scale. Nested sequences with a different "
                      "frame size keep their aspect ratio.")
        note.setWordWrap(True)
        note.setObjectName("Hint")
        f.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self._sync = False
        self.preset.currentIndexChanged.connect(self._preset_changed)
        self.w.valueChanged.connect(self._size_changed)
        self.h.valueChanged.connect(self._size_changed)
        self._size_changed()

    def _preset_changed(self, i):
        wh = self.preset.itemData(i)
        if wh is None or self._sync:
            return
        self._sync = True
        self.w.setValue(wh[0])
        self.h.setValue(wh[1])
        self._sync = False
        self._size_changed()

    def _size_changed(self, *_):
        w, h = self.w.value(), self.h.value()
        a, b = w, h
        while b:
            a, b = b, a % b
        self.aspect.setText(f"{w // a}:{h // a}" if a and w // a < 100 else f"{w / h:.3f}:1")
        if self._sync:
            return
        self._sync = True
        i = next((k for k in range(self.preset.count()) if self.preset.itemData(k) == (w, h)),
                 self.preset.count() - 1)
        self.preset.setCurrentIndex(i)
        self._sync = False

    def values(self) -> tuple[str, int, int, int]:
        # even sizes: H.264 / yuv420p need them
        return (self.name.text().strip(), self.w.value() // 2 * 2, self.h.value() // 2 * 2,
                int(self.fps.currentData()))
