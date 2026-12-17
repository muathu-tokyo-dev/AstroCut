"""Clip menu dialogs like Premiere's: Clip Speed / Duration, Audio Gain, Remove Attributes, Frame Hold Options,
Scene Edit Detection. Each only collects values (values()); MainWindow applies them through the Session."""
from __future__ import annotations

from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFormLayout, QGridLayout, QHBoxLayout, QLabel, QRadioButton, QVBoxLayout)

INTERPOLATIONS = [("sampling", "Frame Sampling"), ("blend", "Frame Blending"), ("flow", "Optical Flow")]
REMOVE_GROUPS = [("motion", "Motion"), ("opacity", "Opacity"), ("remap", "Time Remapping"),
                 ("lumetri", "Lumetri Color"), ("effects", "Video Effects"), ("volume", "Volume"),
                 ("pan", "Panner"), ("gain", "Audio Gain")]
HOLD_ON = ["Source Timecode", "Sequence Timecode", "In Point", "Out Point", "Playhead"]


def _buttons(dlg, lay):
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb) if isinstance(lay, QVBoxLayout) else lay.addRow(bb)
    return bb


class SpeedDialog(QDialog):
    """Clip Speed / Duration: speed and duration linked (chain), Reverse Speed, Maintain Audio Pitch, Ripple Edit,
    Time Interpolation."""

    def __init__(self, parent, speed: float, duration: float, timed: bool, reverse=False, keep_pitch=True,
                 interp="sampling", fmt=None):
        super().__init__(parent)
        self.setWindowTitle("Clip Speed / Duration")
        self.src = duration * speed
        self.timed = timed
        f = QFormLayout(self)
        self.speed = QDoubleSpinBox()
        self.speed.setRange(1, 10000)
        self.speed.setDecimals(2)
        self.speed.setSuffix(" %")
        self.speed.setValue(speed * 100)
        self.speed.setEnabled(timed)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.04, 36000)
        self.duration.setDecimals(3)
        self.duration.setSuffix(" s")
        self.duration.setValue(duration)
        self.link = QCheckBox("Speed and Duration linked")
        self.link.setChecked(True)
        self.link.setEnabled(timed)
        f.addRow("Speed:", self.speed)
        f.addRow("Duration:", self.duration)
        f.addRow("", self.link)
        self.reverse = QCheckBox("Reverse Speed")
        self.reverse.setChecked(reverse)
        self.pitch = QCheckBox("Maintain Audio Pitch")
        self.pitch.setChecked(keep_pitch)
        self.ripple = QCheckBox("Ripple Edit, Shifting Trailing Clips")
        self.ripple.setChecked(True)
        for cb in (self.reverse, self.pitch):
            cb.setEnabled(timed)
        for cb in (self.reverse, self.pitch, self.ripple):
            f.addRow("", cb)
        self.interp = QComboBox()
        for k, label in INTERPOLATIONS:
            self.interp.addItem(label, k)
        self.interp.setCurrentIndex(max(0, self.interp.findData(interp)))
        f.addRow("Time Interpolation:", self.interp)
        _buttons(self, f)
        self.speed.valueChanged.connect(self._from_speed)
        self.duration.valueChanged.connect(self._from_duration)

    def _from_speed(self, v):
        if self.timed and self.link.isChecked():
            self.duration.blockSignals(True)
            self.duration.setValue(self.src / (v / 100))
            self.duration.blockSignals(False)

    def _from_duration(self, v):
        if self.timed and self.link.isChecked():
            self.speed.blockSignals(True)
            self.speed.setValue(self.src / max(1e-6, v) * 100)
            self.speed.blockSignals(False)

    def values(self) -> dict:
        return {"speed": self.speed.value() / 100, "duration": self.duration.value(),
                "reverse": self.reverse.isChecked(), "keep_pitch": self.pitch.isChecked(),
                "ripple": self.ripple.isChecked(), "interp": self.interp.currentData()}


class AudioGainDialog(QDialog):
    """Audio Gain: Set Gain to / Adjust Gain by / Normalize Max Peak to / Normalize All Peaks to, and the
    measured Peak Amplitude."""

    MODES = [("set", "Set Gain to:"), ("adjust", "Adjust Gain by:"), ("max_peak", "Normalize Max Peak to:"),
             ("all_peaks", "Normalize All Peaks to:")]

    def __init__(self, parent, gain: float, peak: float | None):
        super().__init__(parent)
        self.setWindowTitle("Audio Gain")
        lay = QVBoxLayout(self)
        g = QGridLayout()
        self.group = QButtonGroup(self)
        self.radios, self.spins = {}, {}
        start = {"set": gain, "adjust": 0.0, "max_peak": 0.0, "all_peaks": 0.0}
        for i, (k, label) in enumerate(self.MODES):
            rb = QRadioButton(label)
            sp = QDoubleSpinBox()
            sp.setRange(-96, 96)
            sp.setDecimals(1)
            sp.setSuffix(" dB")
            sp.setValue(start[k])
            sp.valueChanged.connect(lambda _v, rb=rb: rb.setChecked(True))
            self.group.addButton(rb, i)
            g.addWidget(rb, i, 0)
            g.addWidget(sp, i, 1)
            self.radios[k], self.spins[k] = rb, sp
        self.radios["set"].setChecked(True)
        lay.addLayout(g)
        self.peak = QLabel("Peak Amplitude: " + ("—" if peak is None else f"{peak:.1f} dB"))
        lay.addWidget(self.peak)
        _buttons(self, lay)

    def values(self) -> tuple[str, float]:
        k = next(k for k, rb in self.radios.items() if rb.isChecked())
        return k, self.spins[k].value()


class RemoveAttributesDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Remove Attributes")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Select the attributes to remove:"))
        self.checks = {}
        for k, label in REMOVE_GROUPS:
            cb = QCheckBox(label)
            cb.setChecked(True)
            self.checks[k] = cb
            lay.addWidget(cb)
        _buttons(self, lay)

    def values(self) -> set:
        return {k for k, cb in self.checks.items() if cb.isChecked()}


class FrameHoldDialog(QDialog):
    """Frame Hold Options: Hold On (Source Timecode / Sequence Timecode / In Point / Out Point / Playhead)."""

    def __init__(self, parent, on: bool, src_time: float, seq_time: float):
        super().__init__(parent)
        self.setWindowTitle("Frame Hold Options")
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.enable = QCheckBox("Hold On")
        self.enable.setChecked(on)
        self.mode = QComboBox()
        self.mode.addItems(HOLD_ON)
        self.mode.setCurrentText("Source Timecode" if on else "Playhead")
        self.time = QDoubleSpinBox()
        self.time.setRange(0, 360000)
        self.time.setDecimals(3)
        self.time.setSuffix(" s")
        self.time.setValue(src_time)
        self._src, self._seq = src_time, seq_time
        self.mode.currentTextChanged.connect(self._mode)
        row.addWidget(self.enable)
        row.addWidget(self.mode)
        row.addWidget(self.time)
        lay.addLayout(row)
        _buttons(self, lay)

    def _mode(self, m):
        self.time.setEnabled(m in ("Source Timecode", "Sequence Timecode"))
        if m == "Sequence Timecode":
            self.time.setValue(self._seq)
        elif m == "Source Timecode":
            self.time.setValue(self._src)

    def values(self) -> tuple[bool, str, float]:
        return self.enable.isChecked(), self.mode.currentText(), self.time.value()


class SceneDetectDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Scene Edit Detection")
        lay = QVBoxLayout(self)
        self.cuts = QCheckBox("Apply a cut at each detected cut point")
        self.cuts.setChecked(True)
        self.markers = QCheckBox("Generate clip markers at each detected cut point")
        lay.addWidget(self.cuts)
        lay.addWidget(self.markers)
        row = QHBoxLayout()
        row.addWidget(QLabel("Sensitivity:"))
        self.sens = QComboBox()
        for label, th in (("Low", 0.45), ("Normal", 0.3), ("High", 0.18)):
            self.sens.addItem(label, th)
        self.sens.setCurrentIndex(1)
        row.addWidget(self.sens)
        lay.addLayout(row)
        _buttons(self, lay)

    def values(self) -> tuple[bool, bool, float]:
        return self.cuts.isChecked(), self.markers.isChecked(), float(self.sens.currentData())
