"""Âm thanh: đồng hồ mức âm, Essential Sound, Audio Track Mixer."""
from __future__ import annotations

import math

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPainter
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDial, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget)

from .. import sound, theme
from ..model import AUDIO_ROLES
from ..session import Session


def to_db(x: float) -> float:
    return 20 * math.log10(max(1e-6, x))


class AudioMeter(QWidget):
    """Đồng hồ âm thanh stereo dọc (−60 … 0 dB), có giữ đỉnh."""

    def __init__(self, width=44):
        super().__init__()
        self.setFixedWidth(width)
        self.setMinimumHeight(80)
        self.levels = [-90.0, -90.0]
        self.peaks = [-90.0, -90.0]

    def set_levels(self, l_db: float, r_db: float):
        for i, v in enumerate((l_db, r_db)):
            self.levels[i] = v if v > self.levels[i] else self.levels[i] - 1.5
            self.peaks[i] = v if v > self.peaks[i] else self.peaks[i] - 0.4
        self.update()

    def reset(self):
        self.levels = [-90.0, -90.0]
        self.peaks = [-90.0, -90.0]
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.PANEL))
        top, bottom = 8, self.height() - 8
        h = bottom - top

        def y_of(db):
            return bottom - h * (max(-60.0, min(0.0, db)) + 60) / 60

        bw = 7
        x0 = 4
        grad = QLinearGradient(0, bottom, 0, top)
        grad.setColorAt(0, QColor(40, 170, 70))
        grad.setColorAt(0.75, QColor(200, 200, 40))
        grad.setColorAt(0.95, QColor(220, 60, 40))
        for i in range(2):
            x = x0 + i * (bw + 2)
            p.fillRect(QRectF(x, top, bw, h), QColor(14, 14, 14))
            y = y_of(self.levels[i])
            p.fillRect(QRectF(x, y, bw, bottom - y), grad)
            yp = y_of(self.peaks[i])
            p.fillRect(QRectF(x, yp, bw, 2), QColor(240, 240, 240) if self.peaks[i] < -0.5 else QColor(255, 40, 40))
        p.setPen(QColor(128, 128, 128))
        f = p.font()
        f.setPixelSize(9)
        p.setFont(f)
        for db in (0, -6, -12, -18, -24, -36, -48):
            y = y_of(db)
            p.drawText(QRectF(x0 + 2 * (bw + 2) + 1, y - 6, self.width() - x0 - 2 * (bw + 2) - 1, 12),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(db))
        p.end()


class EssentialSound(QScrollArea):
    def __init__(self, session: Session, controller):
        super().__init__()
        self.s = session
        self.ctl = controller
        self.setWidgetResizable(True)
        self._lock = False
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 8, 10, 10)
        self.target = QLabel("")
        self.target.setWordWrap(True)
        v.addWidget(self.target)
        lab = QLabel("Audio Type")
        lab.setObjectName("Dim")
        v.addWidget(lab)
        grid = QGridLayout()
        self.role_group = QButtonGroup(self)
        self.role_group.setExclusive(True)
        self.role_buttons = {}
        for i, key in enumerate(("dialogue", "music", "sfx", "ambience")):
            b = QPushButton(AUDIO_ROLES[key])
            b.setCheckable(True)
            b.setMinimumHeight(34)
            b.clicked.connect(lambda _, k=key: self._set_role(k))
            self.role_group.addButton(b)
            self.role_buttons[key] = b
            grid.addWidget(b, i // 2, i % 2)
        v.addLayout(grid)
        clr = QPushButton("Clear Audio Type")
        clr.clicked.connect(lambda: self._set_role(""))
        v.addWidget(clr)

        self.preset_box = QWidget()
        pl = QHBoxLayout(self.preset_box)
        pl.setContentsMargins(0, 8, 0, 0)
        pl.addWidget(QLabel("Preset"))
        self.preset = QComboBox()
        self.preset.setToolTip("Settings for this audio type; editing any of them makes it “(Custom)”")
        self.preset.activated.connect(lambda i: self._set_preset(self.preset.itemData(i)))
        pl.addWidget(self.preset, 1)
        v.addWidget(self.preset_box)

        self.dlg_box = QWidget()
        dl = QVBoxLayout(self.dlg_box)
        dl.setContentsMargins(0, 8, 0, 0)
        dl.addWidget(QLabel("<b>Repair</b>"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Reduce Noise"))
        self.denoise = QSlider(Qt.Orientation.Horizontal)
        self.denoise.setRange(0, 100)
        self.denoise.valueChanged.connect(lambda x: self._set("denoise", x / 100))
        row.addWidget(self.denoise)
        dl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("DeHum"))
        self.dehum = QComboBox()
        for k, n in sound.DEHUM.items():
            self.dehum.addItem(n, k)
        self.dehum.setToolTip("Remove mains hum (50 Hz in Europe / Asia, 60 Hz in the Americas) and its harmonics")
        self.dehum.currentIndexChanged.connect(lambda i: self._set("dehum", self.dehum.itemData(i)))
        row.addWidget(self.dehum, 1)
        dl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("DeEss"))
        self.deess = QSlider(Qt.Orientation.Horizontal)
        self.deess.setRange(0, 100)
        self.deess.setToolTip("Tame harsh “s” and “sh” sounds")
        self.deess.valueChanged.connect(lambda x: self._set("deess", x / 100))
        row.addWidget(self.deess)
        dl.addLayout(row)
        self.enhance = QCheckBox("Clarity (low cut, compression, presence boost)")
        self.enhance.toggled.connect(lambda x: self._set("enhance", bool(x)))
        dl.addWidget(self.enhance)
        v.addWidget(self.dlg_box)

        self.mus_box = QWidget()
        ml = QVBoxLayout(self.mus_box)
        ml.setContentsMargins(0, 8, 0, 0)
        ml.addWidget(QLabel("<b>Ducking</b>"))
        self.duck = QCheckBox("Duck music under dialogue")
        self.duck.toggled.connect(lambda x: self._set("duck", bool(x)))
        ml.addWidget(self.duck)
        row = QHBoxLayout()
        row.addWidget(QLabel("Duck Amount"))
        self.duck_amt = QSlider(Qt.Orientation.Horizontal)
        self.duck_amt.setRange(0, 100)
        self.duck_amt.valueChanged.connect(lambda x: self._set("duck_amount", x / 100))
        row.addWidget(self.duck_amt)
        ml.addLayout(row)
        note = QLabel("Tag voice clips as “Dialogue” so the music knows when to duck.")
        note.setWordWrap(True)
        note.setObjectName("Dim")
        ml.addWidget(note)
        v.addWidget(self.mus_box)

        self.cre_box = QWidget()
        cl = QVBoxLayout(self.cre_box)
        cl.setContentsMargins(0, 8, 0, 0)
        cl.addWidget(QLabel("<b>Creative</b>"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Reverb"))
        self.reverb = QSlider(Qt.Orientation.Horizontal)
        self.reverb.setRange(0, 100)
        self.reverb.valueChanged.connect(lambda x: self._set("reverb", x / 100))
        row.addWidget(self.reverb, 1)
        self.reverb_type = QComboBox()
        for k, (n, _) in sound.REVERB_TYPES.items():
            self.reverb_type.addItem(n, k)
        self.reverb_type.currentIndexChanged.connect(lambda i: self._set("reverb_type", self.reverb_type.itemData(i)))
        row.addWidget(self.reverb_type)
        cl.addLayout(row)
        v.addWidget(self.cre_box)

        v.addWidget(QLabel("<b>Clip Volume</b>"))
        row = QHBoxLayout()
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 300)
        self.vol_lab = QLabel("")
        self.vol_lab.setObjectName("TimecodeSmall")
        self.vol.valueChanged.connect(self._on_vol)
        row.addWidget(self.vol, 1)
        row.addWidget(self.vol_lab)
        v.addLayout(row)

        v.addSpacing(10)
        v.addWidget(QLabel("<b>Loudness</b>"))
        self.lufs = QLabel("Not measured")
        self.lufs.setObjectName("Timecode")
        v.addWidget(self.lufs)
        b = QPushButton("Measure Loudness (LUFS)")
        b.clicked.connect(self.ctl.measure_loudness)
        v.addWidget(b)
        tip = QLabel("YouTube normalizes to about −14 LUFS. Enable “Normalize to −14 LUFS” when exporting.")
        tip.setWordWrap(True)
        tip.setObjectName("Dim")
        v.addWidget(tip)
        v.addStretch(1)
        self.setWidget(body)
        self._editing = False
        session.selectionChanged.connect(self.load)
        session.projectReset.connect(self.load)
        session.changed.connect(self._on_changed)
        self.load()

    def _on_changed(self):
        """Changes made elsewhere (Paste Attributes, another panel) show up here too."""
        if not self._editing and not self._lock and self.isVisible():
            self.load()

    def showEvent(self, e):
        super().showEvent(e)
        self.load()       # it skips updates while hidden

    def _edit(self, live=True):
        self._editing = True
        try:
            self.s.live(audio=True) if live else self.s.commit()
        finally:
            self._editing = False

    def targets(self):
        return [c for c in self.s.selected_clips() if c.kind == "audio"]

    def load(self):
        ts = self.targets()
        c = ts[-1] if ts else None
        self._lock = True
        for b in self.role_buttons.values():
            b.setEnabled(c is not None)
        self.role_group.setExclusive(False)
        for k, b in self.role_buttons.items():
            b.setChecked(bool(c) and c.role == k)
        self.role_group.setExclusive(True)
        self.target.setText(f"<span style='color:#8a8a8a'>Clip:</span> <b>{c.name}</b>" + (
            f" <span style='color:#8a8a8a'>(+{len(ts) - 1} more)</span>" if len(ts) > 1 else "") if c else
            "<span style='color:#8a8a8a'>Select an audio clip in the timeline.</span>")
        self.dlg_box.setVisible(bool(c) and c.role == "dialogue")
        self.mus_box.setVisible(bool(c) and c.role == "music")
        self.cre_box.setVisible(bool(c) and bool(c.role))
        self.preset_box.setVisible(bool(c) and bool(c.role))
        self.preset.clear()
        if c and c.role:
            for n, _ in sound.PRESETS.get(c.role, []):
                self.preset.addItem(n, n)
            self._sync_preset(c)
        if c:
            self.denoise.setValue(int(c.denoise * 100))
            self.dehum.setCurrentIndex(max(0, self.dehum.findData(c.dehum)))
            self.deess.setValue(int(round(c.deess * 100)))
            self.reverb.setValue(int(round(c.reverb * 100)))
            self.reverb_type.setCurrentIndex(max(0, self.reverb_type.findData(c.reverb_type)))
            self.enhance.setChecked(c.enhance)
            self.duck.setChecked(c.duck)
            self.duck_amt.setValue(int(c.duck_amount * 100))
            self.vol.setValue(int(round(c.volume * 100)))
            self.vol_lab.setText(f"{to_db(c.volume):+.1f} dB")
        self.vol.setEnabled(c is not None)
        self._lock = False

    def _set_role(self, key):
        for c in self.targets():
            c.role = key
            if key == "dialogue" and c.denoise == 0:
                c.denoise = 0.3
        self._edit(live=False)
        self.load()

    def _sync_preset(self, c):
        """Show which preset the clip matches; "(Custom)" once a setting differs."""
        name = sound.current_preset(c)
        i = self.preset.findData("")
        if name:
            if i >= 0:
                self.preset.removeItem(i)
            self.preset.setCurrentIndex(self.preset.findData(name))
        else:
            if i < 0:
                self.preset.addItem("(Custom)", "")
                i = self.preset.count() - 1
            self.preset.setCurrentIndex(i)

    def _set_preset(self, name):
        if self._lock or not name:
            return
        done = [c for c in self.targets() if sound.apply_preset(c, name)]
        if done:
            self._edit(live=False)
            self.load()

    def _set(self, attr, val):
        if self._lock:
            return
        ts = self.targets()
        for c in ts:
            setattr(c, attr, val)
        if ts and ts[-1].role:
            self._lock = True
            self._sync_preset(ts[-1])
            self._lock = False
        self._edit()

    def _on_vol(self, x):
        self.vol_lab.setText(f"{to_db(x / 100):+.1f} dB")
        if self._lock:
            return
        for c in self.targets():
            if c.animated("volume"):
                c.set_value("volume", self.s.playhead, x / 100)
            else:
                c.volume = x / 100
        self._edit()


class AudioMixer(QWidget):
    """Audio Track Mixer: fader, cân bằng, M/S theo từng track + Master."""

    def __init__(self, session: Session):
        super().__init__()
        self.s = session
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(8, 8, 8, 8)
        self.lay.setSpacing(6)
        self.strips = QHBoxLayout()
        self.strips.setSpacing(6)
        self.lay.addLayout(self.strips)
        self.lay.addStretch(1)
        self.master = AudioMeter(44)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        lab = QLabel("Master")
        lab.setObjectName("SectionTitle")
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bl.addWidget(lab)
        bl.addWidget(self.master, 1, Qt.AlignmentFlag.AlignHCenter)
        self.lay.addWidget(box)
        session.projectReset.connect(self.build)
        session.structureChanged.connect(self.build)
        self.build()

    def build(self):
        while self.strips.count():
            it = self.strips.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for tr in self.s.project.tracks_of("audio"):
            self.strips.addWidget(self._strip(tr))

    def _strip(self, tr):
        w = QWidget()
        w.setObjectName("MixerStrip")
        w.setFixedWidth(84)
        w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        w.setStyleSheet("#MixerStrip { background:#2a2a2a; border-radius:4px; } "
                        "QWidget { background: transparent; }")
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(3)
        dial = QDial()
        dial.setRange(-100, 100)
        dial.setValue(int(tr.pan * 100))
        dial.setFixedSize(44, 44)
        dial.setNotchesVisible(True)
        dial.setToolTip("Pan left / right")
        pan_lab = QLabel(self._pan_text(tr.pan))
        pan_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pan_lab.setObjectName("Dim")

        def on_pan(x):
            tr.pan = x / 100
            pan_lab.setText(self._pan_text(tr.pan))
            self.s.live(audio=True)
        dial.valueChanged.connect(on_pan)
        v.addWidget(dial, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(pan_lab)
        row = QHBoxLayout()
        for key, txt in (("muted", "M"), ("solo", "S")):
            b = QToolButton()
            b.setText(txt)
            b.setCheckable(True)
            b.setChecked(getattr(tr, key))
            b.setFixedSize(26, 22)
            b.setStyleSheet("QToolButton:checked{background:%s;color:#111;}" % ("#3caa5a" if key == "muted" else "#e1be32"))
            b.toggled.connect(lambda x, k=key: (setattr(tr, k, x), self.s.commit()))
            row.addWidget(b)
        v.addLayout(row)
        fader = QSlider(Qt.Orientation.Vertical)
        fader.setRange(0, 200)
        fader.setValue(int(tr.volume * 100))
        fader.setMinimumHeight(90)
        db = QLabel(f"{to_db(tr.volume):+.1f} dB")
        db.setAlignment(Qt.AlignmentFlag.AlignCenter)
        db.setObjectName("TimecodeSmall")

        def on_vol(x):
            tr.volume = x / 100
            db.setText(f"{to_db(tr.volume):+.1f} dB")
            self.s.live(audio=True)
        fader.valueChanged.connect(on_vol)
        v.addWidget(fader, 1, Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(db)
        name = QLabel(f"<b>{tr.name}</b>")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(name)
        return w

    @staticmethod
    def _pan_text(p):
        if abs(p) < 0.01:
            return "Center"
        return f"{'L' if p < 0 else 'R'} {abs(p) * 100:.0f}"
